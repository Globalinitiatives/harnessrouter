"""Protected A04 service-binding API; it never invokes an external provider."""
from __future__ import annotations
from fastapi import Request
from pydantic import BaseModel, Field
import workplane_authz as az
import workplane_services as services
import workplane_users as users

class InstanceBody(BaseModel):
 provider: str; name: str; capability: str; endpoint: str; interface_version: str = "v1"
class BindingBody(BaseModel):
 workspace_id: str; capability: str; service_id: str; resource_mode: str; credential_ref: str = ""; policy: dict = Field(default_factory=dict)

def register(app, *, error):
 def fail(status, code, message): raise error(status, code, message, "service")
 def caller(request):
  if not az.enabled(): fail(404,"not_found","No such Workplane surface.")
  user=az.user_for_request(request)
  if user is None: fail(401,"invalid_credential","Sign in to manage service bindings.")
  return user
 def store(): return services.ServiceStore()
 def translate(exc):
  if isinstance(exc, services.ServiceNotFound): fail(404,"not_found","No such service.")
  if isinstance(exc, services.ServiceError): fail(400,"validation_error",str(exc))
  raise exc
 @app.get("/v1/workplane/services/catalog")
 async def catalog(request: Request):
  caller(request); return {"capabilities":sorted(services.CAPABILITIES),"resource_modes":sorted(services.RESOURCE_MODES),"firecrawl":services.firecrawl_direct_spec()}
 @app.post("/v1/workplane/services/instances")
 async def create_instance(body: InstanceBody, request: Request):
  user=caller(request)
  if not users.can_administer(user): fail(403,"forbidden","Only an administrator may register a service instance.")
  try: item=store().register_instance(**body.model_dump())
  except Exception as exc: translate(exc)
  return {"service":item.to_json()}
 @app.get("/v1/workplane/services/bindings")
 async def bindings(request: Request, workspace_id: str = ""):
  user=caller(request); rows=store().bindings(org=user.org,workspace_id=workspace_id or None)
  return {"bindings":[row for row in rows if users.can(user,users.PERM_VIEW,resource_owner=row["owner_id"])]}
 @app.post("/v1/workplane/services/bindings")
 async def bind(body: BindingBody, request: Request):
  user=caller(request)
  try: item=store().bind(org=user.org,owner_id=user.id,**body.model_dump())
  except Exception as exc: translate(exc)
  return {"binding":item}
