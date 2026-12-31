import base64
import binascii
import hashlib

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from pydantic import BaseModel, ConfigDict, ValidationError

from src.valhalla.language import tr
from src.valhalla.models.release import Release

# Changing this strands every installed copy: they only accept updates signed with the key they were built with.
PUBLIC_KEY = "dh+qQHkBi+Gqq61788GeAYZRe9hY58N277YEGV1giNs="


class UntrustedUpdateError(Exception):
    pass


class _SignedRelease(BaseModel):
    model_config = ConfigDict(extra="forbid")

    release: str
    signature: str


def describe(installer: bytes, version: str) -> Release:
    return Release(version=version, sha256=hashlib.sha256(installer).hexdigest(), size=len(installer))


def public_key_of(private_key: Ed25519PrivateKey) -> str:
    return base64.b64encode(private_key.public_key().public_bytes_raw()).decode("ascii")


def sign(release: Release, private_key: Ed25519PrivateKey) -> bytes:
    text = release.model_dump_json()
    signature = base64.b64encode(private_key.sign(text.encode("utf-8"))).decode("ascii")
    return _SignedRelease(release=text, signature=signature).model_dump_json().encode("utf-8")


def read_signed(data: bytes, public_key: str) -> Release:
    try:
        signed = _SignedRelease.model_validate_json(data)
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key, validate=True))
        key.verify(base64.b64decode(signed.signature, validate=True), signed.release.encode("utf-8"))
        return Release.model_validate_json(signed.release)
    except (ValidationError, InvalidSignature, binascii.Error, ValueError) as error:
        raise UntrustedUpdateError(tr("The update isn't signed by Valhalla's maker, so it was not installed.")) from error


def check_installer(installer: bytes, release: Release):
    if describe(installer, release.version) != release:
        raise UntrustedUpdateError(tr("The downloaded installer doesn't match the signed release, "
                                      "so it was not installed."))
