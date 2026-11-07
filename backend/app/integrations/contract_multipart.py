"""Starlette multipart parsing with actual streamed request and file byte limits."""

from tempfile import SpooledTemporaryFile
from uuid import uuid4

from fastapi import Request
from python_multipart.multipart import parse_options_header
from starlette.datastructures import FormData, UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser
from starlette.requests import ClientDisconnect

from app.core.errors import ApiError
from app.integrations.contract_files import COPY_CHUNK, MAX_FILE_BYTES
from app.workers.journal_workspaces import upload_workspace

MAX_REQUEST_BYTES = MAX_FILE_BYTES + 64 * 1024


class UploadTooLarge(MultiPartException):
    pass


class LimitedMultipartParser(MultiPartParser):
    def on_headers_finished(self) -> None:
        super().on_headers_finished()
        if self._current_part.file is not None and self.workspace is not None:
            # Starlette's just-created spool is still empty: replace BEFORE any data callback.
            old = self._current_part.file.file
            spool = SpooledTemporaryFile(max_size=self.spool_max_size, dir=self.workspace.path)
            self._current_part.file.file = spool
            self._files_to_close_on_error.append(spool)
            old.close()

    def on_header_field(self, data: bytes, start: int, end: int) -> None:
        self._header_bytes += end - start
        if self._header_bytes > 16 * 1024:
            raise MultiPartException("Multipart headers too large")
        super().on_header_field(data, start, end)

    def on_header_value(self, data: bytes, start: int, end: int) -> None:
        self._header_bytes += end - start
        if self._header_bytes > 16 * 1024:
            raise MultiPartException("Multipart headers too large")
        super().on_header_value(data, start, end)

    def on_end(self) -> None:
        self._complete = True

    async def parse(self) -> FormData:
        form = await super().parse()
        if not self._complete:
            await form.close()
            raise MultiPartException("Incomplete multipart")
        return form

    def on_part_data(self, data: bytes, start: int, end: int) -> None:
        if self._current_part.file is not None:
            # _current_part.file.size counts completed writes, not callbacks queued this chunk.
            self._file_bytes += end - start
            if self._file_bytes > MAX_FILE_BYTES:
                raise UploadTooLarge("File limit exceeded")
        super().on_part_data(data, start, end)

    def __init__(self, *args, workspace=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.workspace = workspace
        self._file_bytes = 0
        self._header_bytes = 0
        self._complete = False


async def read_contract_form(request: Request) -> FormData:
    if (
        request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        != "multipart/form-data"
    ):
        raise ApiError(415, "UNSUPPORTED_MEDIA_TYPE", "A multipart file is required.")
    _, options = parse_options_header(request.headers["content-type"])
    boundary = options.get(b"boundary")
    if not boundary or len(boundary) > 200:
        raise ApiError(400, "INVALID_MULTIPART", "Invalid upload request.")
    length = request.headers.get("content-length")
    if length is not None:
        try:
            size = int(length)
            if size < 0:
                raise ValueError
        except ValueError:
            raise ApiError(400, "INVALID_MULTIPART", "Invalid upload request.") from None
        if size > MAX_REQUEST_BYTES:
            raise ApiError(413, "FILE_TOO_LARGE", "Maximum file size is 20 MiB.")

    async def bounded_stream():
        total = 0
        async for chunk in request.stream():
            total += len(chunk)
            if total > MAX_REQUEST_BYTES:
                raise UploadTooLarge("Request limit exceeded")
            # Limit the parser's queued file data even if ASGI delivers one large chunk.
            for offset in range(0, len(chunk), COPY_CHUNK):
                yield chunk[offset : offset + COPY_CHUNK]

    workspace = upload_workspace(uuid4())
    workspace.__enter__()
    parser = LimitedMultipartParser(
        request.headers, bounded_stream(), max_files=1, max_fields=0, workspace=workspace
    )
    try:
        try:
            form = await parser.parse()
        except BaseException:
            # Cancellation/disconnect can bypass Starlette's MultiPartException cleanup.
            for file in parser._files_to_close_on_error:
                file.close()
            workspace.__exit__(None, None, None)
            raise
    except UploadTooLarge:
        raise ApiError(413, "FILE_TOO_LARGE", "Maximum file size is 20 MiB.") from None
    except (MultiPartException, ClientDisconnect):
        raise ApiError(400, "INVALID_MULTIPART", "Invalid upload request.") from None
    items = form.multi_items()
    if len(items) != 1 or items[0][0] != "file" or not isinstance(items[0][1], UploadFile):
        await form.close()
        workspace.__exit__(None, None, None)
        raise ApiError(422, "VALIDATION_ERROR", "Exactly one file field is required.")
    return ManagedForm(form.multi_items(), workspace)


class ManagedForm(FormData):
    def __init__(self, items, workspace):
        super().__init__(items)
        self.workspace = workspace

    async def close(self):
        if self.workspace is not None:
            await super().close()
            workspace, self.workspace = self.workspace, None
            workspace.__exit__(None, None, None)
