"""
Migration script for Sprint 2: Master Moves Metadata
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
    """Add master_moves columns to analysis tables"""
    engine = create_engine(DATABASE_URL)
    
    tables_to_update = ["analyses", "played_game_analyses"]
    
    with engine.connect() as conn:
        for table in tables_to_update:
            try:
                logger.info(f"Adding column master_moves to {table}...")
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN master_moves TEXT"))
                conn.commit()
                logger.info(f"Successfully added column to {table}")
            except Exception as e:
                if "duplicate column name" in str(e).lower():
                    logger.info(f"Column master_moves already exists in {table}, skipping.")
                else:
                    logger.warning(f"Error adding column to {table}: {e}")
    
    logger.info("✅ Sprint 2 migrations completed!")

if __name__ == "__main__":
    run_migration()
