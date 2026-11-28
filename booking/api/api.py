from ninja_extra import NinjaExtraAPI
from ninja_jwt.controller import NinjaJWTDefaultController

from .router import panel, public, webhooks

api = NinjaExtraAPI(title="SAVAX API", version="1.0.0", urls_namespace="api")
api.register_controllers(NinjaJWTDefaultController)
api.add_router("/public", public)
api.add_router("/panel", panel)
api.add_router("/webhooks", webhooks)
