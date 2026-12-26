"""
seed_festival.py
Quick utility script to populate mock active festival metrics for demonstration.
"""
import os
import sys
from datetime import date, datetime, timedelta

# Ensure current directory is in the Python path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

try:
    from db_session import SessionLocal
    from models.festival import Festival, FestivalProductAnalytics
except ImportError:
    # Fallback path adjustment if structure requires it
    sys.path.append(os.path.join(os.path.dirname(__file__), 'app'))
    from db_session import SessionLocal
    from models.festival import Festival, FestivalProductAnalytics

def seed_demo_data():
    db = SessionLocal()
    try:
        print("🚀 Initializing Festival Engine mock context...")
        
        # System date is June 20, 2026
        today = date(2026, 6, 20)
        
        # 1. Create an active festival wrapping around today's date
        active_festival = Festival(
            festival_name="Mega Summer Carnival 2026",
            start_date=today - timedelta(days=3),  # Started 3 days ago
            end_date=today + timedelta(days=4),    # Ends in 4 days
            is_active=True,
            year=2026,
            reminder_days_before=5,
            created_at=datetime.utcnow() - timedelta(days=3)
        )
        db.add(active_festival)
        db.flush()  # Extract the newly generated ID
        
        print(f"✅ Active Festival Context Created: '{active_festival.festival_name}' (ID: {active_festival.id})")
        
        # 2. Add distinct product analytics variations to make the frontend charts dynamic
        # High movers will show high demand index, slow movers will lag behind
        mock_products = [
            {"product_id": 101, "opening": 250, "closing": 40,  "normal_rate": 8.0},   # Extreme Velocity Mover
            {"product_id": 102, "opening": 180, "closing": 55,  "normal_rate": 12.0},  # High Velocity Mover
            {"product_id": 103, "opening": 150, "closing": 110, "normal_rate": 10.0},  # Stable/Normal Mover
            {"product_id": 104, "opening": 120, "closing": 112, "normal_rate": 6.0},   # Slow Mover
            {"product_id": 105, "opening": 300, "closing": 295, "normal_rate": 15.0},  # Critical Underperformer
        ]
        
        total_days = max((active_festival.end_date - active_festival.start_date).days, 1)
        elapsed_hours = 72.0  # 3 days simulation length
        
        print("📊 Injecting product depletion metrics...")
        for index, p in enumerate(mock_products):
            units_depleted = max(p["opening"] - p["closing"], 0)
            depletion_rate_per_day = units_depleted / total_days
            depletion_rate_per_hour = units_depleted / elapsed_hours
            festival_demand_index = depletion_rate_per_day / p["normal_rate"]
            
            analytics = FestivalProductAnalytics(
                festival_id=active_festival.id,
                product_id=p["product_id"],
                opening_stock=p["opening"],
                closing_stock=p["closing"],
                units_depleted=units_depleted,
                depletion_rate_per_day=depletion_rate_per_day,
                depletion_rate_per_hour=depletion_rate_per_hour,
                normal_depletion_rate=p["normal_rate"],
                festival_demand_index=festival_demand_index,
                demand_rank=index + 1
            )
            db.add(analytics)
            
        db.commit()
        print("\n🎉 Seeding completed successfully! Refresh your UI dashboard now.")
        
    except Exception as e:
        db.rollback()
        print(f"❌ Error while seeding data: {str(e)}")
    finally:
        db.close()

if __name__ == "__main__":
    seed_demo_data()