from datetime import datetime
from sqlalchemy import Column, Integer, String, Date, DateTime, Float, ForeignKey, Boolean, Text
from sqlalchemy.orm import relationship
from sqlalchemy.ext.declarative import declarative_base

Base = declarative_base()

class Festival(Base):
    __tablename__ = "festivals"

    id = Column(Integer, primary_key=True, index=True)
    festival_name = Column(String(100), nullable=False)
    year = Column(Integer, nullable=False)
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    reminder_days_before = Column(Integer, default=7)
    is_active = Column(Boolean, default=False)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    analytics = relationship("FestivalProductAnalytics", back_populates="festival", cascade="all, delete-orphan")
    reminders = relationship("FestivalReminder", back_populates="festival", cascade="all, delete-orphan")


class FestivalProductAnalytics(Base):
    __tablename__ = "festival_product_analytics"

    id = Column(Integer, primary_key=True, index=True)
    festival_id = Column(Integer, ForeignKey("festivals.id", ondelete="CASCADE"), nullable=False)
    product_id = Column(Integer, index=True, nullable=False)
    opening_stock = Column(Integer, default=0)
    closing_stock = Column(Integer, default=0)
    units_depleted = Column(Integer, default=0)
    depletion_rate_per_day = Column(Float, default=0.0)
    depletion_rate_per_hour = Column(Float, default=0.0)
    normal_depletion_rate = Column(Float, default=1.0)
    festival_demand_index = Column(Float, default=1.0)
    demand_rank = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    festival = relationship("Festival", back_populates="analytics")


class FestivalReminder(Base):
    __tablename__ = "festival_reminders"

    id = Column(Integer, primary_key=True, index=True)
    festival_id = Column(Integer, ForeignKey("festivals.id", ondelete="CASCADE"), nullable=False)
    target_festival_name = Column(String(100), nullable=False)
    target_year = Column(Integer, nullable=False)
    message = Column(Text, nullable=False)
    is_read = Column(Boolean, default=False)
    sent_at = Column(DateTime, default=datetime.utcnow)

    festival = relationship("Festival", back_populates="reminders")
    recommendations = relationship("FestivalRecommendation", back_populates="reminder", cascade="all, delete-orphan")


class FestivalRecommendation(Base):
    __tablename__ = "festival_recommendations"

    id = Column(Integer, primary_key=True, index=True)
    reminder_id = Column(Integer, ForeignKey("festival_reminders.id", ondelete="CASCADE"), nullable=False)
    product_id = Column(Integer, nullable=False)
    recommended_stock_increase_pct = Column(Float, nullable=False)

    reminder = relationship("FestivalReminder", back_populates="recommendations")