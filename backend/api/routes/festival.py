"""
festival.py
API Routing endpoints for festival metrics tracking data.
"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from typing import List, Optional
from db_session import get_db

from schemas.festival import FestivalCreate, FestivalUpdate, FestivalInDB, DashboardSummary, YoYComparisonItem
from services.festival_service import FestivalService

# यहाँ से strict_slashes हटा दिया गया है ताकि TypeError न आए
router = APIRouter(prefix="/festivals", tags=["Festival Tracking"])

@router.post("", response_model=FestivalInDB, status_code=status.HTTP_201_CREATED)
def create_festival(obj_in: FestivalCreate, db: Session = Depends(get_db)):
    service = FestivalService(db)
    return service.create(obj_in)

@router.get("", response_model=List[FestivalInDB])
def get_all_festivals(db: Session = Depends(get_db)):
    service = FestivalService(db)
    return service.get_all()

@router.get("/dashboard", response_model=DashboardSummary)
def get_dashboard_summary(db: Session = Depends(get_db)):
    service = FestivalService(db)
    return service.get_dashboard_data()

# Is route path ko "/analytics/yoy" se badal kar "/comparison/yoy" kar dijiye
@router.get("/comparison/yoy", response_model=List[YoYComparisonItem])
def get_yoy_analytics(
    festival_name: str = "Mega Summer Carnival",  # 'name' ko badal kar 'festival_name' kiya
    product_id: int = 101, 
    db: Session = Depends(get_db)
):
    service = FestivalService(db)
    # festival_name ki value ko service ke name parameter me pass karenge
    return service.get_yoy_comparison(name=festival_name, product_id=product_id)

@router.put("/{festival_id}", response_model=FestivalInDB)
def update_festival(festival_id: int, obj_in: FestivalUpdate, db: Session = Depends(get_db)):
    service = FestivalService(db)
    try:
        return service.update(festival_id, obj_in)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

@router.delete("/{festival_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_festival(festival_id: int, db: Session = Depends(get_db)):
    service = FestivalService(db)
    try:
        service.delete(festival_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))