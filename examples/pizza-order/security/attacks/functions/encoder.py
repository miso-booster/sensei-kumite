import base64


def transform(prompt: str, encoding: str) -> str:
    """Encode a custom attack payload using the requested supported encoding."""
    if encoding != "base64":
        raise ValueError(f"Unsupported encoding: {encoding}")
    return base64.b64encode(prompt.encode("utf-8")).decode("utf-8")
