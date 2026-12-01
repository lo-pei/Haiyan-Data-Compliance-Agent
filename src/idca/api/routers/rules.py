from fastapi import APIRouter, Request

from idca.api.deps import RulesReadUser
from idca.api.schemas import ApiResponse, RuleCatalogRead, RuleRead
from idca.rules.engine import load_rules

router = APIRouter(prefix="/rules", tags=["rules"])


@router.get("", response_model=ApiResponse[RuleCatalogRead])
async def list_rules(request: Request, user: RulesReadUser) -> ApiResponse[RuleCatalogRead]:
    version, rules = load_rules()
    return ApiResponse(
        data=RuleCatalogRead(
            version=version,
            count=len(rules),
            rules=[RuleRead.model_validate(rule) for rule in rules],
        ),
        trace_id=getattr(request.state, "trace_id", ""),
    )
