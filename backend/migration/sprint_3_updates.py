"""
Migration script for Sprint 3: Personalized Puzzles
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
    """Create personalized_puzzles table"""
    engine = create_engine(DATABASE_URL)
    
    create_table_sql = """
    CREATE TABLE IF NOT EXISTS personalized_puzzles (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id TEXT NOT NULL,
        game_id TEXT NOT NULL,
        fen TEXT NOT NULL,
        player_move TEXT NOT NULL,
        best_move TEXT NOT NULL,
        eval_loss FLOAT NOT NULL,
        game_phase TEXT,
        motif_type TEXT,
        is_solved BOOLEAN DEFAULT 0,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        last_attempted DATETIME,
        attempts_count INTEGER DEFAULT 0
    )
    """
    
    with engine.connect() as conn:
        try:
            logger.info("Creating personalized_puzzles table...")
            conn.execute(text(create_table_sql))
            conn.commit()
            logger.info("Successfully created personalized_puzzles table")
        except Exception as e:
            logger.error(f"Error creating table: {e}")
    
    logger.info("✅ Sprint 3 migrations completed!")

if __name__ == "__main__":
    run_migration()
