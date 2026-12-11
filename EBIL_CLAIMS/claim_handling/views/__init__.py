"""Claim-handling views, split by area."""
from .admin_tools import claims_import, import_preview, import_template, reference_item, reference_list, reference_lists  # noqa: F401
from .api import add_new_claim, claim_detail_api, create_claim, search_claim, update_claim, view_claim_api  # noqa: F401
from .claims import (  # noqa: F401
                          claim_delete,
                          claim_detail,
                          claim_duplicates,
                          claim_edit,
                          claim_history,
                          claim_new,
                          claim_print,
                          claims_bulk,
                          claims_export,
                          claims_list,
                          export_download,
                          export_status,
                          global_search,
                          legal_claims_page,
)
from .insight import dashboard, reports_claims, reports_data, reports_trends, reports_underwriters  # noqa: F401
