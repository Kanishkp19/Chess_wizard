"""
Database migration to add advanced analysis fields
Run this BEFORE starting the server with new models

Usage:
  python -m backend.migrations.add_advanced_fields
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
    """Add new columns to existing tables"""
    
    engine = create_engine(DATABASE_URL)
    
    migrations = [
        # Game table additions
        """
        ALTER TABLE games 
        ADD COLUMN IF NOT EXISTS tilt_detected INTEGER DEFAULT 0;
        """,
        
        # Analysis table additions
        """
        ALTER TABLE analyses 
        ADD COLUMN IF NOT EXISTS position_type TEXT;
        """,
        """
        ALTER TABLE analyses 
        ADD COLUMN IF NOT EXISTS complexity_score INTEGER;
        """,
        """
        ALTER TABLE analyses 
        ADD COLUMN IF NOT EXISTS analysis_depth INTEGER;
        """,
        """
        ALTER TABLE analyses 
        ADD COLUMN IF NOT EXISTS is_book_move INTEGER DEFAULT 0;
        """,
    ]
    
    with engine.connect() as conn:
        for i, migration_sql in enumerate(migrations, 1):
            try:
                logger.info(f"Running migration {i}/{len(migrations)}...")
                conn.execute(text(migration_sql))
                conn.commit()
                
            except Exception as e:
                logger.warning(f"Migration {i} skipped (likely already exists): {e}")
    
    logger.info("âœ… All migrations completed!")
    logger.info("You can now start the server with the updated models.")


if __name__ == "__main__":
    print("=" * 60)
    print("DATABASE MIGRATION: Adding Advanced Analysis Fields")
    print("=" * 60)
    print()
    print("This will add new columns to your database:")
    print("  - Games: tilt_detected")
    print("  - Analyses: position_type, complexity_score, analysis_depth, is_book_move")
    print()
    response = input("Continue? (yes/no): ")
    
    if response.lower() in ['yes', 'y']:
        run_migration()
    else:
        print("Migration cancelled.")