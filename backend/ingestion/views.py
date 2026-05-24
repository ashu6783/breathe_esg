from rest_framework.decorators import api_view, permission_classes, parser_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.response import Response

from core.models import SourceSystem
from core.permissions import get_active_org
from core.serializers import IngestionBatchSerializer
from .parsers.base import ParserError
from .service import ingest_file


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser])
def upload(request):
    """
    multipart: file=<upload>, source=<sap|utility|travel>
    Returns the resulting batch with counts (received / loaded / failed / flagged).
    """
    org = get_active_org(request)
    source = request.data.get("source")
    upload_file = request.FILES.get("file")

    if source not in dict(SourceSystem.choices):
        return Response({"detail": f"source must be one of {list(dict(SourceSystem.choices))}"},
                        status=400)
    if not upload_file:
        return Response({"detail": "no file provided"}, status=400)

    try:
        batch = ingest_file(
            organization=org, source_system=source,
            filename=upload_file.name, file_bytes=upload_file.read(),
            user=request.user,
        )
    except ParserError as e:
        return Response({"detail": f"could not process file: {e}"}, status=422)

    return Response(IngestionBatchSerializer(batch).data, status=201)
