"""
Migration script for Sprint 1: ELO Model and Personalized Puzzles
"""

import sys
import os

# Add parent directory to path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../..')))

from sqlalchemy import create_engine, text
from backend.app.database import DATABASE_URL
from backend.app.models import Base
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def run_migration():
    """Add new columns and tables"""
    engine = create_engine(DATABASE_URL)
    
    # 1. Create new table PersonalizedPuzzle if it doesn't exist
    logger.info("Checking/Creating new tables...")
    Base.metadata.create_all(engine)
    
    # 2. Add columns to UserStats
    columns = [
        ("internal_elo_rating", "FLOAT DEFAULT 1200.0"),
        ("chess_com_username", "TEXT"),
        ("recommended_difficulty", "TEXT DEFAULT 'beginner'")
    ]
    
    with engine.connect() as conn:
        for col_name, col_type in columns:
            try:
                logger.info(f"Adding column {col_name} to user_stats...")
                conn.execute(text(f"ALTER TABLE user_stats ADD COLUMN {col_name} {col_type}"))
                conn.commit()
                logger.info(f"Successfully added {col_name}")
            except Exception as e:
                if "duplicate column name" in str(e).lower():
                    logger.info(f"Column {col_name} already exists, skipping.")
                else:
                    logger.warning(f"Error adding column {col_name}: {e}")
    
    logger.info("✅ Sprint 1 migrations completed!")

if __name__ == "__main__":
    run_migration()
