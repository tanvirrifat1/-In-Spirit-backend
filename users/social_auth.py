"""Sign in with Google and Apple without Firebase.

The app gets an ID token (a JWT) from Google or Apple and sends it here. We
check its signature against the provider's public keys and its issuer,
audience and expiry, then trust only the claims inside it.
"""
import hashlib
import hmac

import jwt
from django.conf import settings
from django.db import transaction

from .models import User

GOOGLE_KEYS_URL = 'https://www.googleapis.com/oauth2/v3/certs'
GOOGLE_ISSUERS = ('https://accounts.google.com', 'accounts.google.com')
APPLE_KEYS_URL = 'https://appleid.apple.com/auth/keys'
APPLE_ISSUER = 'https://appleid.apple.com'

# PyJWKClient caches the downloaded keys, so keep one per provider.
_google_keys = jwt.PyJWKClient(GOOGLE_KEYS_URL, cache_keys=True, lifespan=3600)
_apple_keys = jwt.PyJWKClient(APPLE_KEYS_URL, cache_keys=True, lifespan=3600)


class SocialAuthError(Exception):
    """The token is invalid, or it can't be matched to an account."""


def _decode(token, keys, audience, issuer):
    if not token or not isinstance(token, str):
        raise SocialAuthError('Missing token.')
    if not audience:
        raise SocialAuthError('Sign-in is not configured on the server.')
    try:
        signing_key = keys.get_signing_key_from_jwt(token)
        return jwt.decode(
            token,
            signing_key.key,
            algorithms=['RS256'],
            audience=list(audience),
            issuer=issuer,
            options={'require': ['exp', 'iat', 'iss', 'aud', 'sub']},
            leeway=60,
        )
    except jwt.PyJWKClientError as e:
        raise SocialAuthError('Could not check the token. Please try again.') from e
    except jwt.InvalidTokenError as e:
        raise SocialAuthError('Invalid or expired token.') from e


def _is_true(value):
    # Apple sends email_verified as the string "true", Google as a boolean.
    return value is True or value == 'true'


def verify_google_token(id_token):
    claims = _decode(
        id_token, _google_keys, settings.GOOGLE_CLIENT_IDS, list(GOOGLE_ISSUERS),
    )
    if not claims.get('email') or not _is_true(claims.get('email_verified')):
        raise SocialAuthError('Your Google account has no verified email.')
    return claims


def verify_apple_token(identity_token, raw_nonce):
    claims = _decode(
        identity_token, _apple_keys, settings.APPLE_CLIENT_IDS, APPLE_ISSUER,
    )
    # The app gave Apple sha256(raw_nonce); the token carries that hash. It
    # ties the token to this sign-in, so a stolen token can't be replayed.
    if not raw_nonce or not isinstance(raw_nonce, str):
        raise SocialAuthError('Missing nonce.')
    expected = hashlib.sha256(raw_nonce.encode()).hexdigest()
    if not hmac.compare_digest(str(claims.get('nonce', '')), expected):
        raise SocialAuthError('Invalid nonce.')
    return claims


@transaction.atomic
def user_for_claims(provider_field, claims, name=None):
    """Finds the user by the provider's id (`sub`), else links the account
    with the same verified email, else creates one. Returns (user, created)."""
    sub = claims['sub']
    user = User.objects.select_for_update().filter(**{provider_field: sub}).first()
    if user:
        return user, False

    email = claims.get('email')
    if not email or not _is_true(claims.get('email_verified')):
        raise SocialAuthError('We could not get a verified email from this account.')
    email = email.strip().lower()

    user = User.objects.select_for_update().filter(email__iexact=email).first()
    created = user is None
    if created:
        user = User(email=email)
        user.set_unusable_password()
    elif not user.is_verified:
        # Someone signed up with this email but never confirmed it, so that
        # password may not belong to the email's owner. The provider just
        # proved ownership: drop the password so only the owner gets in.
        user.set_unusable_password()

    setattr(user, provider_field, sub)
    user.is_active = True
    user.is_verified = True
    if name and not user.name:
        user.name = name[:150]
    user.save()
    return user, created
