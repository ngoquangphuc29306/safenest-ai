"""HTTP-only helpers shared by the two opt-in private-file APIs."""

from fastapi import Response

FILE_BODY = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["file"],
                    "additionalProperties": False,
                    "properties": {"file": {"type": "string", "format": "binary"}},
                }
            }
        },
    }
}

FILE_CONTENT_RESPONSES = {
    200: {
        "description": "Authorized file bytes; never a Storage URL.",
        "content": {
            mime: {"schema": {"type": "string", "format": "binary"}}
            for mime in ("application/pdf", "image/jpeg", "image/png")
        },
        "headers": {
            "Cache-Control": {"schema": {"type": "string"}, "description": "no-store"},
            "X-Content-Type-Options": {"schema": {"type": "string"}, "description": "nosniff"},
        },
    }
}


def document_response(result):
    metadata, data = result
    extension = {"application/pdf": "pdf", "image/jpeg": "jpg", "image/png": "png"}[
        metadata.detected_content_type
    ]
    return Response(
        data,
        media_type=metadata.detected_content_type,
        headers={
            "Content-Disposition": f'attachment; filename="document.{extension}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
