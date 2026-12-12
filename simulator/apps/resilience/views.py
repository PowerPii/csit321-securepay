"""GET /sim/network/health (v2 self-healing): the echo test through the network.

Called by the gateway's watchdog every few seconds (docs/v2/SELF-HEALING.md). The reply is
signed like every /sim answer and holds node states and queue sizes only, never card data.
"""
from django.views.decorators.http import require_GET

from apps.common.http import gateway_only, json_reply
from apps.network import acquirer


@require_GET
@gateway_only
def health(request):
    return json_reply(acquirer.health(), signed=True)
