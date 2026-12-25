import os
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from mcp.server.mcpserver import MCPServer
from starlette.testclient import TestClient

from render_auth import auth_options


class RenderAuthTests(unittest.TestCase):
    def test_hosted_auth(self):
        env = dict(RENDER="true", RENDER_EXTERNAL_URL="https://personal.example",
                   AUTH0_ISSUER="https://tenant.example/", AUTH0_CLIENT_ID="chat",
                   AUTH0_OWNER_SUB="owner")
        with patch.dict(os.environ, env):
            options = auth_options()
        resource = env["RENDER_EXTERNAL_URL"] + "/mcp"
        private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        now = int(time.time())
        claims = dict(iss=env["AUTH0_ISSUER"], aud=resource, sub="owner", azp="chat",
                      exp=now+600, iat=now, scope="web:extract")
        server = MCPServer("Auth test", **options)
        app = server.streamable_http_app(host="0.0.0.0", stateless_http=True, json_response=True)
        request = dict(jsonrpc="2.0", id=1, method="tools/list")
        with TestClient(app) as client, patch.object(options["token_verifier"].keys,
                "get_signing_key_from_jwt", return_value=SimpleNamespace(key=private.public_key())):
            headers = {"Accept": "application/json, text/event-stream"}
            response = client.post("/mcp", json=request, headers=headers)
            self.assertEqual(response.status_code, 401)
            url = resource.replace("/mcp", "/.well-known/oauth-protected-resource/mcp")
            self.assertIn(url, response.headers["www-authenticate"])
            self.assertEqual(client.get(url).json()["authorization_servers"], [env["AUTH0_ISSUER"]])
            for change, expected in [({}, 200), ({"sub": "another"}, 401),
                                     ({"aud": "other"}, 401), ({"iss": "other"}, 401),
                                     ({"azp": "other"}, 401), ({"exp": now-1}, 401),
                                     ({"scope": "other"}, 403)]:
                with self.subTest(change=change):
                    token = jwt.encode({**claims, **change}, private, algorithm="RS256")
                    response = client.post("/mcp", json=request,
                                           headers={**headers, "Authorization": "Bearer "+token})
                    self.assertEqual(response.status_code, expected)
                    if expected == 200:
                        self.assertIn("result", response.json())
            token = jwt.encode({**claims, "sub": "private-test-subject"}, private, algorithm="RS256")
            with self.assertLogs("render_auth", level="WARNING") as logs:
                response = client.post("/mcp", json=request,
                                       headers={**headers, "Authorization": "Bearer "+token})
            self.assertEqual(response.status_code, 401)
            self.assertEqual([record.getMessage() for record in logs.records],
                             ["mcp_auth rejected reason=owner"])

    def test_missing_hosted_config(self):
        with patch.dict(os.environ, {"RENDER": "true"}, clear=True), self.assertRaises(KeyError):
            auth_options()
