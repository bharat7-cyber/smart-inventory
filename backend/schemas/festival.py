from pydantic import BaseModel, Field
from datetime import date, datetime
from typing import List, Optional

class FestivalBase(BaseModel):
    festival_name: str = Field(..., example="Diwali")
    year: int = Field(..., example=2026)
    start_date: date
    end_date: date
    reminder_days_before: int = Field(7, example=7)
    notes: Optional[str] = None

class FestivalCreate(FestivalBase):
    pass

class FestivalUpdate(BaseModel):
    festival_name: Optional[str] = None
    year: Optional[int] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    reminder_days_before: Optional[int] = None
    notes: Optional[str] = None
    is_active: Optional[bool] = None

class FestivalInDB(FestivalBase):
    id: int
    is_active: bool
    created_at: datetime

    class Config:
        from_attributes = True

class ProductAnalyticsResponse(BaseModel):
    product_id: int
    opening_stock: int
    closing_stock: int
    units_depleted: int
    depletion_rate_per_day: float
    depletion_rate_per_hour: float
    festival_demand_index: float
    demand_rank: Optional[int]

    class Config:
        from_attributes = True

class RecommendationResponse(BaseModel):
    product_id: int
    recommended_stock_increase_pct: float

    class Config:
        from_attributes = True

class ReminderResponse(BaseModel):
    id: int
    target_festival_name: str
    target_year: int
    message: str
    is_read: bool
    sent_at: datetime
    recommendations: List[RecommendationResponse] = []

    class Config:
        from_attributes = True

class YoYComparisonItem(BaseModel):
    year: int
    units_depleted: int
    depletion_rate_per_day: float
    festival_demand_index: float

class DashboardSummary(BaseModel):
    active_festival: Optional[FestivalInDB] = None
    top_movers: List[ProductAnalyticsResponse] = []
    slow_movers: List[ProductAnalyticsResponse] = []
    reminders: List[ReminderResponse] = []