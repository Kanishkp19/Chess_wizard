"""
Migration script for Sprint 4: Performance History
"""

import sys
import os

# Add parent directory to path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../..')))

from sqlalchemy import create_engine, text
from backend.app.database import DATABASE_URL
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def run_migration():
    """Create performance_history table"""
    engine = create_engine(DATABASE_URL)
    
    create_table_sql = """
    CREATE TABLE IF NOT EXISTS performance_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id TEXT NOT NULL,
        game_id TEXT NOT NULL,
        recorded_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        elo_rating FLOAT NOT NULL,
        accuracy FLOAT NOT NULL,
        difficulty TEXT NOT NULL
    )
    """
    
    with engine.connect() as conn:
        try:
            logger.info("Creating performance_history table...")
            conn.execute(text(create_table_sql))
            conn.commit()
            logger.info("Successfully created performance_history table")
        except Exception as e:
            logger.error(f"Error creating table: {e}")
    
    logger.info("✅ Sprint 4 migrations completed!")

if __name__ == "__main__":
    run_migration()
