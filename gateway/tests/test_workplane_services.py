from __future__ import annotations
import os, tempfile, unittest
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workplane_services import ServiceError, ServiceStore, firecrawl_direct_spec

class ServiceStoreTests(unittest.TestCase):
 def setUp(self): self.tmp=tempfile.TemporaryDirectory(); self.store=ServiceStore(Path(self.tmp.name)/"services.db")
 def tearDown(self): self.tmp.cleanup()
 def test_binding_is_tenant_scoped_and_never_contains_a_credential(self):
  service=self.store.register_instance(provider="firecrawl", name="Research browser", capability="web_research", endpoint="https://example.invalid")
  bound=self.store.bind(org="acme", workspace_id="ws", owner_id="ada", capability="web_research", service_id=service.id, resource_mode="customer_owned", credential_ref="secret:firecrawl")
  self.assertEqual(self.store.bindings(org="acme")[0]["id"],bound["id"]); self.assertEqual(self.store.bindings(org="other"),[])
  self.assertNotIn("secret-value",repr(bound))
 def test_binding_refuses_plaintext_credential_and_capability_mismatch(self):
  service=self.store.register_instance(provider="firecrawl", name="Research browser", capability="web_research", endpoint="https://example.invalid")
  with self.assertRaises(ServiceError): self.store.bind(org="a",workspace_id="w",owner_id="u",capability="web_research",service_id=service.id,resource_mode="managed",credential_ref="token")
  with self.assertRaises(ServiceError): self.store.bind(org="a",workspace_id="w",owner_id="u",capability="browser",service_id=service.id,resource_mode="managed")
 def test_firecrawl_spec_is_configurable_and_unverified(self):
  os.environ["HR_FIRECRAWL_URL"]="https://test.invalid"; self.assertEqual(firecrawl_direct_spec()["endpoint"],"https://test.invalid"); self.assertFalse(firecrawl_direct_spec()["live_calls"])
if __name__ == "__main__": unittest.main()
