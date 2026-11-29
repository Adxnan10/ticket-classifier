from fastapi import APIRouter

router = APIRouter()


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


# TODO: POST /tickets
# TODO: GET /tickets/{ticket_id}
# TODO: GET /tickets
# TODO: POST /tickets/{ticket_id}/reclassify 
