from __future__ import annotations
import os, tempfile, unittest
from types import SimpleNamespace
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import workplane_service_routes as routes
def error(status, code, message, param): return HTTPException(status_code=status, detail=message)
class Routes(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.old=os.environ.get('HR_WORKPLANE_SERVICES_STORE');os.environ['HR_WORKPLANE_SERVICES_STORE']=os.path.join(self.tmp.name,'s.db')
  self.enabled,self.who=routes.az.enabled,routes.az.user_for_request;self.user=SimpleNamespace(id='ada',org='acme',role='user',active=True);routes.az.enabled=lambda:True;routes.az.user_for_request=lambda r:self.user
  app=FastAPI();routes.register(app,error=error);self.client=TestClient(app)
 def tearDown(self):
  self.client.close();routes.az.enabled,routes.az.user_for_request=self.enabled,self.who
  if self.old is None: os.environ.pop('HR_WORKPLANE_SERVICES_STORE',None)
  else: os.environ['HR_WORKPLANE_SERVICES_STORE']=self.old
  self.tmp.cleanup()
 def test_only_admin_registers_instance_and_owner_binding_is_concealed(self):
  denied=self.client.post('/v1/workplane/services/instances',json={'provider':'x','name':'x','capability':'browser','endpoint':'https://x'})
  self.assertEqual(denied.status_code,403)
  self.user=SimpleNamespace(id='root',org='acme',role='administrator',active=True)
  instance=self.client.post('/v1/workplane/services/instances',json={'provider':'x','name':'x','capability':'browser','endpoint':'https://x'}).json()['service']
  self.user=SimpleNamespace(id='ada',org='acme',role='user',active=True)
  self.assertEqual(self.client.post('/v1/workplane/services/bindings',json={'workspace_id':'w','capability':'browser','service_id':instance['id'],'resource_mode':'customer_owned'}).status_code,200)
  self.user=SimpleNamespace(id='sam',org='acme',role='user',active=True)
  self.assertEqual(self.client.get('/v1/workplane/services/bindings').json()['bindings'],[])
if __name__=='__main__': unittest.main()
