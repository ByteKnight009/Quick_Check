from pydantic import BaseModel, Field


class LocationSuggestion(BaseModel):
    id: str
    label: str
    full_address: str
    lat: float = Field(ge=-90.0, le=90.0)
    lon: float = Field(ge=-180.0, le=180.0)
    pincode: str | None = None
    city: str | None = None
    state: str | None = None


class LocationSearchResponse(BaseModel):
    query: str
    results: list[LocationSuggestion] = Field(default_factory=list)
