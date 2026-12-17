"""Merchants and their API keys (FR-MER-01 to FR-MER-03, FR-MER-10).

A merchant is either created by an administrator, or registers itself (sprint 10, FR-MER-01):
then it carries its business details and contact email, and an administrator can approve it
only after that email is verified. Each merchant has one active API key and one signing secret.
"""
import hashlib

from django.db import models
from django.db.models import Q

from apps.common import crypto
from apps.common.ids import new_id, random_base62

API_KEY_PREFIX = "sp_test_"  # test mode; kept as the v1 name
LIVE_API_KEY_PREFIX = "sp_live_"  # v2: live mode ("live" is still sandbox money)
API_KEY_BODY_LENGTH = 40
SIGNING_SECRET_PREFIX = "whsec_"  # nosec B105


class Merchant(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending"
        ACTIVE = "active"
        REJECTED = "rejected"
        SUSPENDED = "suspended"  # FR-ADM-02: API and dashboard off; can be reinstated
        DEACTIVATED = "deactivated"  # permanent: keys revoked, history kept

    public_id = models.CharField(max_length=32, unique=True, editable=False)
    name = models.CharField(max_length=120)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    # Encrypted `whsec_...`; signs webhooks and API replies (API-CONTRACT.md section 2).
    signing_secret_encrypted = models.TextField(editable=False)
    webhook_url = models.URLField(max_length=2048, blank=True)
    webhook_url_approved = models.BooleanField(default=False)  # FR-ADM-13
    # Per-merchant ceiling set by an administrator (FR-ADM-07); null = only the global limit.
    max_amount_cents = models.PositiveIntegerField(null=True, blank=True)
    # Self-registration (D7). Blank for merchants an administrator created.
    registration_number = models.CharField(max_length=10, blank=True)  # Singapore UEN
    website = models.URLField(max_length=300, blank=True)
    contact_name = models.CharField(max_length=120, blank=True)
    contact_email = models.EmailField(max_length=254, blank=True)
    email_verified_at = models.DateTimeField(null=True, blank=True)
    status_reason = models.CharField(max_length=200, blank=True)  # suspension or deactivation

    # v2 small-merchant revision (docs/v2/SIGN-UP.md). A self-registered merchant works in
    # test mode as soon as its email is verified; live mode waits for one go-live review.
    class SellerType(models.TextChoices):
        BUSINESS = "business"  # has (or will give) a UEN; may use the API
        PERSONAL = "personal"  # no UEN: identity by Singpass, links and QR only, capped

    class LiveStatus(models.TextChoices):
        NOT_STARTED = "not_started"
        PENDING = "pending"  # a go-live request waits for an administrator
        APPROVED = "approved"
        REJECTED = "rejected"  # may correct the details and ask again

    seller_type = models.CharField(max_length=16, choices=SellerType.choices,
                                   default=SellerType.BUSINESS)
    # Merchants an administrator created, and those approved before v2, are live already.
    live_status = models.CharField(max_length=16, choices=LiveStatus.choices,
                                   default=LiveStatus.APPROVED)
    live_status_reason = models.CharField(max_length=200, blank=True)
    live_approved_at = models.DateTimeField(null=True, blank=True)
    # Personal sellers: the identity Myinfo gave (simulated). Only the name and a masked
    # NRIC are kept; the digest stops one person opening two personal seller accounts.
    identity_verified_at = models.DateTimeField(null=True, blank=True)
    identity_name = models.CharField(max_length=120, blank=True)
    identity_nric_masked = models.CharField(max_length=9, blank=True)  # S****567D
    identity_nric_digest = models.CharField(max_length=64, blank=True, editable=False)
    identity_notice_version = models.CharField(max_length=16, blank=True)
    # The bank account payouts go to, once approved at go-live. The number is encrypted.
    payout_bank = models.CharField(max_length=60, blank=True)
    payout_account_name = models.CharField(max_length=120, blank=True)
    payout_account_last4 = models.CharField(max_length=4, blank=True)
    payout_account_number_encrypted = models.TextField(blank=True, editable=False)
    # v2: when Kopi Bank confirmed the account (exists, right type, name and UEN match).
    # Payouts only go to a confirmed account; accounts from before this are not confirmed.
    payout_account_verified_at = models.DateTimeField(null=True, blank=True)
    # Getting-started checklist: steps the gateway cannot see for itself.
    link_shared_at = models.DateTimeField(null=True, blank=True)
    checklist_dismissed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=["pending", "active", "rejected", "suspended",
                                         "deactivated"]),
                name="merchant_status_valid",
            ),
            # "This business is already registered" (UC-15); a rejected one may apply again.
            models.UniqueConstraint(
                fields=["registration_number"],
                condition=~Q(registration_number="") & ~Q(status="rejected"),
                name="merchant_uen_unique",
            ),
            models.CheckConstraint(
                condition=Q(seller_type__in=["business", "personal"]),
                name="merchant_seller_type_valid",
            ),
            models.CheckConstraint(
                condition=Q(live_status__in=["not_started", "pending", "approved", "rejected"]),
                name="merchant_live_status_valid",
            ),
            # One personal seller account per person.
            models.UniqueConstraint(
                fields=["identity_nric_digest"], condition=~Q(identity_nric_digest=""),
                name="merchant_identity_unique",
            ),
        ]

    def __str__(self):
        return f"{self.name} ({self.public_id})"

    # DRF treats the authenticated principal as request.user; a merchant authenticated by
    # API key is the user of a merchant API request.
    is_authenticated = True
    is_anonymous = False

    @property
    def is_active_merchant(self) -> bool:
        return self.status == self.Status.ACTIVE

    @property
    def self_registered(self) -> bool:
        return bool(self.contact_email)

    @property
    def is_personal(self) -> bool:
        return self.seller_type == self.SellerType.PERSONAL

    @property
    def seller_tier(self) -> str:
        """The tier name apps.ledger.payouts reads for PAYOUT_WAIT_DAYS."""
        return self.seller_type

    @property
    def can_go_live(self) -> bool:
        """Live mode is open: the merchant is active and its go-live request was approved."""
        return self.is_active_merchant and self.live_status == self.LiveStatus.APPROVED

    @property
    def signing_secret(self) -> str:
        return crypto.decrypt(self.signing_secret_encrypted)

    def save(self, *args, **kwargs):
        if not self.public_id:
            self.public_id = new_id("mer")
        if not self.signing_secret_encrypted:
            self.rotate_signing_secret()
        super().save(*args, **kwargs)

    def rotate_signing_secret(self) -> str:
        """Set a new signing secret and return it. Show it to the merchant once."""
        secret = SIGNING_SECRET_PREFIX + random_base62(32)
        self.signing_secret_encrypted = crypto.encrypt(secret)
        return secret


def digest_api_key(key: str) -> str:
    """SHA-256 of the full key. Enough for a 238-bit random key; lets us look it up by index."""
    return hashlib.sha256(key.encode()).hexdigest()


class ApiKeyQuerySet(models.QuerySet):
    def active(self):
        return self.filter(revoked_at__isnull=True)


class ApiKey(models.Model):
    """A merchant API key. Only the digest is stored; the key is shown once (FR-MER-03)."""

    merchant = models.ForeignKey(Merchant, on_delete=models.PROTECT, related_name="api_keys")
    public_id = models.CharField(max_length=32, unique=True, editable=False)
    digest = models.CharField(max_length=64, unique=True, editable=False)
    # First characters after the prefix, so staff can tell keys apart without seeing them.
    hint = models.CharField(max_length=24, editable=False)
    # v2 test and live mode: a key works in exactly one mode, and everything it creates or
    # reads (payments, refunds, payouts, balance) belongs to that mode only.
    livemode = models.BooleanField(default=False, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    objects = ApiKeyQuerySet.as_manager()

    class Meta:
        constraints = [
            # One active key per merchant and mode: rotation revokes the old key and issues
            # the new one in the same transaction (FR-MER-04).
            models.UniqueConstraint(
                fields=["merchant", "livemode"], condition=Q(revoked_at__isnull=True),
                name="one_active_api_key_per_merchant_mode",
            ),
        ]

    def __str__(self):
        return f"{self.hint}... ({'revoked' if self.revoked_at else 'active'})"

    @property
    def mode(self) -> str:
        return "live" if self.livemode else "test"

    @classmethod
    def issue(cls, merchant: Merchant, livemode: bool = False) -> tuple["ApiKey", str]:
        """Create a key for the merchant and return it with the plaintext, to show once."""
        prefix = LIVE_API_KEY_PREFIX if livemode else API_KEY_PREFIX
        plaintext = prefix + random_base62(API_KEY_BODY_LENGTH)
        api_key = cls.objects.create(
            merchant=merchant,
            public_id=new_id("key"),
            digest=digest_api_key(plaintext),
            hint=plaintext[: len(prefix) + 4],
            livemode=livemode,
        )
        return api_key, plaintext


def parse_mode(value, param: str = "mode") -> bool:
    """'test' (or nothing) -> False, 'live' -> True; anything else is a 400."""
    from apps.common.errors import invalid

    if value in (None, "", "test"):
        return False
    if value == "live":
        return True
    raise invalid("invalid_field", "mode must be 'test' or 'live'.", param=param)


class LiveApplication(models.Model):
    """One request to go live, or to move a personal seller up to a business (v2).

    The details wait here until an administrator approves them; only then are they copied to
    the merchant, so a rejected request changes nothing. The bank account number is encrypted
    and only its last four digits are ever shown.
    """

    class Kind(models.TextChoices):
        GO_LIVE = "go_live"
        UPGRADE = "upgrade"  # personal seller to business: same merchant, history kept

    class Status(models.TextChoices):
        PENDING = "pending"
        APPROVED = "approved"
        REJECTED = "rejected"

    public_id = models.CharField(max_length=32, unique=True, editable=False)  # gol_...
    merchant = models.ForeignKey(Merchant, on_delete=models.PROTECT,
                                 related_name="live_applications")
    kind = models.CharField(max_length=16, choices=Kind.choices)
    seller_type = models.CharField(max_length=16, choices=Merchant.SellerType.choices)
    business_name = models.CharField(max_length=120, blank=True)
    registration_number = models.CharField(max_length=10, blank=True)
    website = models.URLField(max_length=300, blank=True)
    bank = models.CharField(max_length=60, blank=True)
    account_name = models.CharField(max_length=120, blank=True)
    account_last4 = models.CharField(max_length=4, blank=True)
    account_number_encrypted = models.TextField(blank=True, editable=False)
    account_verified_at = models.DateTimeField(null=True, blank=True)  # by Kopi Bank (v2)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    reason = models.CharField(max_length=200, blank=True)
    submitted_by = models.CharField(max_length=40, blank=True)  # stf_...
    decided_by = models.CharField(max_length=40, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["merchant"], condition=Q(status="pending"),
                                    name="one_pending_live_application"),
        ]

    def __str__(self):
        return f"{self.public_id} {self.kind} ({self.status})"

    def save(self, *args, **kwargs):
        if not self.public_id:
            self.public_id = new_id("gol")
        super().save(*args, **kwargs)
