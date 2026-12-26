from sqlalchemy.orm import Session
from datetime import date
from typing import List, Optional

# FIXED: Absolute clean import
from models.festival import Festival, FestivalProductAnalytics, FestivalReminder, FestivalRecommendation

class FestivalRepository:
    def __init__(self, db: Session):
        self.db = db

    def create_festival(self, schema: Festival) -> Festival:
        self.db.add(schema)
        self.db.commit()
        self.db.refresh(schema)
        return schema

    def get_festival(self, festival_id: int) -> Optional[Festival]:
        return self.db.query(Festival).filter(Festival.id == festival_id).first()

    def get_all_festivals(self) -> List[Festival]:
        return self.db.query(Festival).order_by(Festival.start_date.desc()).all()

    def get_active_festival(self) -> Optional[Festival]:
        return self.db.query(Festival).filter(Festival.is_active == True).first()

    def get_festivals_by_status_date(self, target_date: date, should_be_active: bool) -> List[Festival]:
        if should_be_active:
            return self.db.query(Festival).filter(Festival.start_date <= target_date, Festival.end_date >= target_date, Festival.is_active == False).all()
        else:
            return self.db.query(Festival).filter(Festival.end_date < target_date, Festival.is_active == True).all()

    def get_upcoming_festivals_for_reminders(self, target_date: date) -> List[Festival]:
        return self.db.query(Festival).filter(Festival.start_date > target_date).all()

    def delete_festival(self, festival: Festival) -> None:
        self.db.delete(festival)
        self.db.commit()

    def save(self) -> None:
        self.db.commit()

    def get_analytics_for_festival(self, festival_id: int) -> List[FestivalProductAnalytics]:
        return self.db.query(FestivalProductAnalytics).filter(FestivalProductAnalytics.festival_id == festival_id).order_by(FestivalProductAnalytics.demand_rank.asc()).all()

    def get_historical_analytics_by_name(self, name: str) -> List[FestivalProductAnalytics]:
        return self.db.query(FestivalProductAnalytics).join(Festival).filter(Festival.festival_name == name).all()

    def get_unread_reminders(self) -> List[FestivalReminder]:
        return self.db.query(FestivalReminder).filter(FestivalReminder.is_read == False).all()