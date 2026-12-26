from datetime import date, datetime
from sqlalchemy.orm import Session
from typing import List, Dict, Any

from services.festival_repository import FestivalRepository
from models.festival import Festival, FestivalProductAnalytics, FestivalReminder, FestivalRecommendation
from schemas.festival import FestivalCreate, FestivalUpdate

class FestivalService:
    def __init__(self, db: Session):
        self.repo = FestivalRepository(db)

    def create(self, data: FestivalCreate) -> Festival:
        festival = Festival(**data.dict())
        return self.repo.create_festival(festival)

    def update(self, festival_id: int, data: FestivalUpdate) -> Festival:
        festival = self.repo.get_festival(festival_id)
        if not festival:
            raise ValueError("Festival not found")
        for key, value in data.dict(exclude_unset=True).items():
            setattr(festival, key, value)
        self.repo.save()
        return festival

    def delete(self, festival_id: int) -> None:
        festival = self.repo.get_festival(festival_id)
        if not festival:
            raise ValueError("Festival not found")
        self.repo.delete_festival(festival)

    def get_all(self) -> List[Festival]:
        return self.repo.get_all_festivals()

    def sync_tracking_engine(self) -> None:
        today = date.today()
        
        to_activate = self.repo.get_festivals_by_status_date(today, should_be_active=True)
        for f in to_activate:
            f.is_active = True
            self._initialize_festival_products(f)

        to_deactivate = self.repo.get_festivals_by_status_date(today, should_be_active=False)
        for f in to_deactivate:
            f.is_active = False
            self._finalize_festival_analytics(f)
            
        self.repo.save()

    def aggregate_realtime_metrics(self) -> None:
        active_festival = self.repo.get_active_festival()
        if not active_festival:
            return

        total_days = max((active_festival.end_date - active_festival.start_date).days, 1)
        elapsed_hours = max((datetime.utcnow() - active_festival.created_at).total_seconds() / 3600.0, 1.0)

        analytics_records = self.repo.get_analytics_for_festival(active_festival.id)
        for record in analytics_records:
            current_stock = self._get_current_shelf_stock(record.product_id)
            record.closing_stock = current_stock
            record.units_depleted = max(record.opening_stock - current_stock, 0)
            record.depletion_rate_per_day = record.units_depleted / total_days
            record.depletion_rate_per_hour = record.units_depleted / elapsed_hours
            
            normal_rate = max(record.normal_depletion_rate, 0.1)
            record.festival_demand_index = record.depletion_rate_per_day / normal_rate

        self.repo.save()

    def run_smart_reminders(self) -> None:
        today = date.today()
        upcoming = self.repo.get_upcoming_festivals_for_reminders(today)
        
        for f in upcoming:
            days_until = (f.start_date - today).days
            if days_until == f.reminder_days_before:
                historical = self.repo.get_historical_analytics_by_name(f.festival_name)
                if not historical:
                    continue

                reminder = FestivalReminder(
                    festival_id=f.id,
                    target_festival_name=f.festival_name,
                    target_year=f.year,
                    message=f"Upcoming Festival Alert: {f.festival_name} begins in {days_until} days. Restocking recommended."
                )
                self.repo.db.add(reminder)
                self.repo.db.flush()

                sorted_hist = sorted(historical, key=lambda x: x.festival_demand_index, reverse=True)
                for item in sorted_hist[:3]:
                    increase = 15.0
                    if item.festival_demand_index >= 10.0:
                        increase = 30.0
                    elif item.festival_demand_index >= 5.0:
                        increase = 20.0

                    rec = FestivalRecommendation(
                        reminder_id=reminder.id,
                        product_id=item.product_id,
                        recommended_stock_increase_pct=increase
                    )
                    self.repo.db.add(rec)
        self.repo.save()

    def get_dashboard_data(self) -> Dict[str, Any]:
        active = self.repo.get_active_festival()
        top_movers = []
        slow_movers = []
        
        if active:
            records = self.repo.get_analytics_for_festival(active.id)
            sorted_records = sorted(records, key=lambda x: x.festival_demand_index, reverse=True)
            top_movers = sorted_records[:5]
            slow_movers = sorted_records[-5:]

        unread_reminders = self.repo.get_unread_reminders() if hasattr(self.repo, 'get_unread_reminders') else []
        return {
            "active_festival": active,
            "top_movers": top_movers,
            "slow_movers": slow_movers,
            "reminders": unread_reminders
        }

    def get_yoy_comparison(self, name: str, product_id: int) -> List[Dict[str, Any]]:
        records = self.repo.db.query(FestivalProductAnalytics).join(Festival).filter(
            Festival.festival_name == name,
            FestivalProductAnalytics.product_id == product_id
        ).order_by(Festival.year.asc()).all()
        
        return [{
            "year": r.festival.year,
            "units_depleted": r.units_depleted,
            "depletion_rate_per_day": r.depletion_rate_per_day,
            "festival_demand_index": r.festival_demand_index
        } for r in records]

    def _initialize_festival_products(self, festival: Festival) -> None:
        mock_product_ids = [101, 102, 103, 104, 105]
        for p_id in mock_product_ids:
            opening = self._get_current_shelf_stock(p_id)
            normal_rate = self._get_historical_normal_rate(p_id)
            analytics = FestivalProductAnalytics(
                festival_id=festival.id,
                product_id=p_id,
                opening_stock=opening,
                closing_stock=opening,
                normal_depletion_rate=normal_rate
            )
            self.repo.db.add(analytics)

    def _finalize_festival_analytics(self, festival: Festival) -> None:
        records = self.repo.get_analytics_for_festival(festival.id)
        sorted_records = sorted(records, key=lambda x: x.units_depleted, reverse=True)
        for index, record in enumerate(sorted_records):
            record.demand_rank = index + 1

    def _get_current_shelf_stock(self, product_id: int) -> int:
        return 150

    def _get_historical_normal_rate(self, product_id: int) -> float:
        return 10.0