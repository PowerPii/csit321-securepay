"""Hosted checkout API for frontend/checkout (same origin, no login).

JSON only, so a cross-site form post cannot reach it (the browser would need a CORS
preflight). Replies are never cached, and the card number is never echoed or logged.
"""
from rest_framework.response import Response

from apps.checkout import saved_card, service
from apps.common.clientip import client_ip
from apps.common.views import PublicJSONView, body_or_empty
from apps.customers.service import COOKIE as CUSTOMER_COOKIE
from apps.redteam import service as red_team


class CheckoutView(PublicJSONView):
    pass


class SessionView(CheckoutView):
    """GET: order summary and current state (C3, and C6/C7 after a reload)."""

    def get(self, request, session_id):
        return Response(service.to_dict(service.load(session_id)))


class CardView(CheckoutView):
    """POST {number, expiry_month, expiry_year, cvc, email?}: vault the card."""

    def post(self, request, session_id):
        payment = service.load(session_id)
        payment = service.attach_card(payment, self.body(request), request.request_id)
        return Response(service.to_dict(payment))


class SubmitView(CheckoutView):
    """POST {} (or {amount, currency} as shown, checked against the stored payment): pay.
    Answers with the result once the simulator answered or timed out."""

    def post(self, request, session_id):
        payment = service.load(session_id)
        service.check_amount(payment, body_or_empty(request), request.request_id)
        # v2: a red-team bot's own address, for a payment of its live run (apps/redteam).
        ip = red_team.bot_ip(request, payment) or client_ip(request)
        payment = service.submit(payment, request.request_id, ip=ip,
                                 customer_token=request.COOKIES.get(CUSTOMER_COOKIE))
        return Response(service.to_dict(payment))


class AgeProofView(CheckoutView):
    """POST {proof, public_signals, credential, signature}: the bank's zero-knowledge proof
    that the shopper is old enough (v2, docs/v2/ZK-AGE.md). Never a birth date."""

    def post(self, request, session_id):
        from apps.agecheck import service as agecheck

        payment = service.load(session_id)
        if payment.status != "created":
            raise service._session_closed(payment)
        payment = agecheck.submit(payment, self.body(request), request.request_id)
        return Response(service.to_dict(payment))


class VerifyView(CheckoutView):
    """POST {code}: the 6-digit code from the email (C5)."""

    def post(self, request, session_id):
        payment = service.load(session_id)
        payment = service.verify(payment, self.body(request), request.request_id)
        return Response(service.to_dict(payment))


class ResendView(CheckoutView):
    """POST {}: email a new code, which replaces the old one."""

    def post(self, request, session_id):
        payment = service.load(session_id)
        payment = service.resend(payment, request.request_id)
        return Response(service.to_dict(payment))


class PasskeyOptionsView(CheckoutView):
    """POST {}: v2, {options} to approve this payment with a passkey of the signed-in
    shopper (navigator.credentials.get())."""

    def post(self, request, session_id):
        payment = service.load(session_id)
        return Response(service.passkey_options(payment, request.COOKIES.get(CUSTOMER_COOKIE)))


class PasskeyVerifyView(CheckoutView):
    """POST {credential}: v2, the passkey answer, in place of the 6-digit code."""

    def post(self, request, session_id):
        payment = service.load(session_id)
        payment = service.verify_passkey(payment, self.body(request), request.request_id,
                                         request.COOKIES.get(CUSTOMER_COOKIE))
        return Response(service.to_dict(payment))


class SavedCardsView(CheckoutView):
    """GET: v2 network tokens, the signed-in shopper's saved cards for this checkout."""

    def get(self, request, session_id):
        payment = service.load(session_id)
        return Response(saved_card.cards_for(payment, request.COOKIES.get(CUSTOMER_COOKIE)))


class SavedCardOptionsView(CheckoutView):
    """POST {saved_card}: v2, {options} for the passkey that saved card is bound to."""

    def post(self, request, session_id):
        payment = service.load(session_id)
        return Response(saved_card.pay_options(payment, self.body(request),
                                               request.COOKIES.get(CUSTOMER_COOKIE)))


class SavedCardPayView(CheckoutView):
    """POST {saved_card, credential, privacy_consent, email?}: v2, pay with the saved card's
    network token. Answers like submit."""

    def post(self, request, session_id):
        payment = service.load(session_id)
        ip = red_team.bot_ip(request, payment) or client_ip(request)
        payment = saved_card.pay(payment, self.body(request), request.request_id, ip,
                                 request.COOKIES.get(CUSTOMER_COOKIE))
        return Response(service.to_dict(payment))


class AgentPayView(CheckoutView):
    """POST {mandate, amount, currency, signed_at, nonce, signature}: v2 agentic payments,
    an AI agent pays under the shopper's mandate (docs/v2/AGENTIC.md). Answers like submit;
    403 with the reason when the mandate does not allow it."""

    def post(self, request, session_id):
        from apps.mandates import pay as agent_pay

        payment = service.load(session_id)
        payment = agent_pay.pay(payment, self.body(request), request.request_id,
                                client_ip(request))
        return Response(service.to_dict(payment))


class PayNowView(CheckoutView):
    """POST {privacy_consent, email?}: v2 simulated PayNow, the QR for this payment
    (docs/v2/PAYNOW.md). Nothing is taken until the shopper pays it at Kopi Bank."""

    def post(self, request, session_id):
        from apps.checkout import paynow

        payment = service.load(session_id)
        payment = paynow.start(payment, self.body(request), request.request_id)
        return Response(service.to_dict(payment))


class VerifyCheckView(CheckoutView):
    """POST {}: v2, asked every few seconds while the checkout waits for the shopper to
    approve the payment in the Kopi Bank app. Answers like submit."""

    def post(self, request, session_id):
        payment = service.load(session_id)
        payment = service.check_bank_approval(payment, request.request_id)
        return Response(service.to_dict(payment))


class PayNowCheckView(CheckoutView):
    """POST {}: v2 simulated PayNow, asked every few seconds while the QR shows. Answers
    like submit once the shopper has paid."""

    def post(self, request, session_id):
        from apps.checkout import paynow

        payment = service.load(session_id)
        ip = red_team.bot_ip(request, payment) or client_ip(request)
        payment = paynow.check(payment, request.request_id, ip,
                               request.COOKIES.get(CUSTOMER_COOKIE))
        return Response(service.to_dict(payment))


class PayNowCancelView(CheckoutView):
    """POST {}: v2 simulated PayNow, "Pay by card instead". If the QR was already paid,
    the payment goes ahead with PayNow and the answer says so."""

    def post(self, request, session_id):
        from apps.checkout import paynow

        payment = service.load(session_id)
        ip = red_team.bot_ip(request, payment) or client_ip(request)
        payment = paynow.stop(payment, request.request_id, ip,
                              request.COOKIES.get(CUSTOMER_COOKIE))
        return Response(service.to_dict(payment))


class ResultView(SessionView):
    pass
