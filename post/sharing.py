"""Public share links for posts: /p/<token>/.

The token is the post id signed with the secret key, so links can't be
guessed or made up for other posts, and no extra column is needed. Only
published posts open; a deleted post's link stops working.
"""
from django.core import signing

_SALT = 'post-share'


def share_token(post):
    return signing.Signer(salt=_SALT).sign(str(post.pk))


def post_id_from_token(token):
    try:
        return int(signing.Signer(salt=_SALT).unsign(token))
    except (signing.BadSignature, ValueError):
        return None
