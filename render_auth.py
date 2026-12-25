import asyncio
import logging
import os
from urllib.parse import urlsplit

import jwt
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings

logger = logging.getLogger(__name__)

SCOPE = "web:extract"


class OwnerVerifier:
    def __init__(self, issuer, resource, client, owner):
        self.issuer = issuer
        self.resource = resource
        self.client = client
        self.owner = owner
        self.keys = jwt.PyJWKClient(issuer + ".well-known/jwks.json", timeout=4)

    async def verify_token(self, token):
        if len(token) > 16384:
            logger.warning("mcp_auth rejected reason=token_length")
            return None
        try:
            key = await asyncio.to_thread(self.keys.get_signing_key_from_jwt, token)
            claims = jwt.decode(token, key.key, algorithms=["RS256"], issuer=self.issuer,
                                audience=self.resource, options={"require": ["exp", "iat", "sub"]})
        except (jwt.PyJWTError, OSError, ValueError) as error:
            # Exception messages can contain claims or key IDs. Log only the category.
            logger.warning("mcp_auth rejected reason=%s", type(error).__name__)
            return None
        client = claims.get("azp", claims.get("client_id"))
        scope = claims.get("scope", "")
        if client != self.client:
            logger.warning("mcp_auth rejected reason=client")
            return None
        if claims["sub"] != self.owner:
            logger.warning("mcp_auth rejected reason=owner")
            return None
        if not isinstance(scope, str):
            logger.warning("mcp_auth rejected reason=scope_type")
            return None
        return AccessToken(token=token, client_id=client, subject=self.owner,
                           scopes=scope.split(), expires_at=claims["exp"],
                           resource=self.resource, claims={"iss": self.issuer})


def auth_options():
    if not (os.getenv("RENDER") or os.getenv("MCP_REQUIRE_AUTH")):
        return {}
    issuer = os.environ["AUTH0_ISSUER"].rstrip("/") + "/"
    origin = os.environ["RENDER_EXTERNAL_URL"].rstrip("/")
    for url in (issuer, origin):
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
                or parsed.query or parsed.fragment or parsed.path not in ("", "/")):
            raise ValueError("Expected HTTPS origin")
    resource = origin + "/mcp"
    client, owner = os.environ["AUTH0_CLIENT_ID"], os.environ["AUTH0_OWNER_SUB"]
    if not client.strip() or not owner.strip():
        raise ValueError("Missing owner or OAuth client")
    return dict(auth=AuthSettings(issuer_url=issuer, resource_server_url=resource,
                                  required_scopes=[SCOPE], validate_token_resource=True),
                token_verifier=OwnerVerifier(issuer, resource, client, owner))
