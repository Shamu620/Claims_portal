"""JSON API. Same rules as the HTML pages: everything goes through services.py."""
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from core.permissions import Action, Allows

from .. import services
from ..models import Claim
from ..serializers import SERIALIZER_BY_CATEGORY

MAX_API_PAGE_SIZE = 100


def _error(exc):
    return Response(exc.errors, status=exc.status_code)


def _serialize(claim):
    serializer_class = SERIALIZER_BY_CATEGORY.get(claim.category)
    return serializer_class(claim).data if serializer_class else None


@api_view(['POST'])
@permission_classes([IsAuthenticated, Allows.to(Action.CREATE)])
def add_new_claim(request):
    if not isinstance(request.data, dict):
        return Response({"error": "Expected a JSON object."}, status=status.HTTP_400_BAD_REQUEST)
    try:
        claim = services.create_claim(dict(request.data), request.user)
    except services.ServiceError as exc:
        return _error(exc)
    return Response(_serialize(claim), status=status.HTTP_201_CREATED)


create_claim = add_new_claim  # old /create_claim/ URL


@api_view(['PATCH'])
@permission_classes([IsAuthenticated, Allows.to(Action.EDIT)])
def update_claim(request, pk):
    if not isinstance(request.data, dict):
        return Response({"error": "Expected a JSON object."}, status=status.HTTP_400_BAD_REQUEST)
    data = dict(request.data)
    try:
        claim = services.update_claim(pk, data, request.user,
                                      expected_updated_at=data.get('expected_updated_at'),
                                      reason=data.get('reason') or '')
    except services.ServiceError as exc:
        return _error(exc)
    claim = Claim.objects.with_refs().get(pk=claim.pk)
    return Response(_serialize(claim), status=status.HTTP_200_OK)


@api_view(['GET'])
@permission_classes([IsAuthenticated, Allows.to(Action.VIEW)])
def claim_detail_api(request, pk):
    claim = Claim.objects.with_refs().with_days_pending().filter(pk=pk).first()
    if claim is None:
        return Response({"error": "Claim not found. It may have been deleted."}, status=status.HTTP_404_NOT_FOUND)
    data = _serialize(claim)
    data['days_pending'] = claim.days_pending
    data['last_updated_at'] = claim.updated_at.isoformat()
    return Response(data)


def _paginate(request, queryset):
    try:
        page = max(int(request.query_params.get('page', 1)), 1)
        page_size = min(max(int(request.query_params.get('page_size', 50)), 1), MAX_API_PAGE_SIZE)
    except (TypeError, ValueError):
        page, page_size = 1, 50
    total = queryset.count()
    offset = (page - 1) * page_size
    return total, page, page_size, queryset[offset:offset + page_size]


def _serialize_many(claims):
    return [d for d in (_serialize(c) for c in claims) if d is not None]


_RELATED = ('branch', 'handler', 'underwriter', 'circumstance', 'motor_details__motor_class',
            'motor_details__assessor', 'non_motor_details__cover_type', 'credit_life_details__claim_trigger')


@api_view(['GET'])
@permission_classes([IsAuthenticated, Allows.to(Action.VIEW)])
def view_claim_api(request):
    queryset = Claim.objects.filter(category='Motor').select_related(*_RELATED).order_by('id')
    total, page, page_size, page_qs = _paginate(request, queryset)
    return Response({"count": total, "page": page, "page_size": page_size, "results": _serialize_many(page_qs)})


@api_view(['GET'])
@permission_classes([IsAuthenticated, Allows.to(Action.VIEW)])
def search_claim(request, search_value):
    search_value = (search_value or '').strip()[:100]
    if not search_value:
        return Response({"error": "A search value is required"}, status=status.HTTP_400_BAD_REQUEST)
    queryset = (Claim.objects.filter(name_of_insured__icontains=search_value).select_related(*_RELATED)
                .order_by('id'))
    total, page, page_size, page_qs = _paginate(request, queryset)
    if total == 0:
        return Response({"error": "No claim matches that name"}, status=status.HTTP_404_NOT_FOUND)
    return Response({"count": total, "page": page, "page_size": page_size, "results": _serialize_many(page_qs)})
