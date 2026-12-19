"""RFC 8785 canonical JSON, restricted to cross-language safe integers."""

import hashlib
import math

import rfc8785

from menumotion_specs.models import HashedDocument, JsonValue

MAX_SAFE_INTEGER = 9007199254740991


def validate_json(value: object) -> None:
    if value is None or isinstance(value, bool):
        return
    if isinstance(value, str):
        if any(0xD800 <= ord(character) <= 0xDFFF for character in value):
            raise ValueError("Unpaired Unicode surrogate")
    elif isinstance(value, (int, float)):
        if abs(value) > MAX_SAFE_INTEGER or not math.isfinite(value):
            raise ValueError("Numbers must be finite and within the safe integer range")
    elif isinstance(value, list):
        for item in value:
            validate_json(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError("Object keys must be strings")
            validate_json(key)
            validate_json(item)
    else:
        raise ValueError("Only JSON values can be canonicalized")


def canonical_json(value: JsonValue) -> bytes:
    validate_json(value)
    return rfc8785.dumps(value)


def content_hash(value: JsonValue) -> str:
    return "sha256:" + hashlib.sha256(canonical_json(value)).hexdigest()


def spec_content_hash(spec: HashedDocument) -> str:
    return content_hash(spec.model_dump(mode="json", exclude={"content_hash"}))


def seal[T: HashedDocument](spec: T) -> T:
    return spec.model_copy(update={"content_hash": spec_content_hash(spec)})


def verify_content_hash(spec: HashedDocument) -> bool:
    return spec.content_hash is not None and spec.content_hash == spec_content_hash(spec)
