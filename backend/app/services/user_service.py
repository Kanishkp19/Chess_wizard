from sqlalchemy.orm import Session
from ..models import UserStats, PlayedGame, DifficultyLevel, AnalysisStatus, GamePhase
from ..schemas import DifficultyLevel
from .external_api_service import external_api_service
import logging
from datetime import datetime
from typing import List, Dict, Optional

logger = logging.getLogger(__name__)

class UserService:
    def update_user_elo(self, db: Session, user_id: str, game_performance_elo: float):
        """
        Update user's internal ELO based on a single game's performance.
        Uses a simple moving average or K-factor approach.
        """
        # For simplicity, we update the difficulty-specific stats
        # but we could also have a global rating.
        stats = db.query(UserStats).filter(UserStats.user_id == user_id).all()
        
        for stat in stats:
            # Update internal ELO rating
            # K-factor of 32 for responsiveness
            k = 32
            current_elo = stat.internal_elo_rating or 1200.0
            new_elo = current_elo + (k * (game_performance_elo - current_elo) / 1000.0) # Scaled dampening
            stat.internal_elo_rating = round(new_elo, 1)
            
        db.commit()

    def get_adaptive_recommendation(self, db: Session, user_id: str) -> DifficultyLevel:
        """
        Analyze recent performance to recommend a difficulty level.
        """
        # Look at last 5 games
        recent_games = db.query(PlayedGame).filter(
            PlayedGame.user_id == user_id,
            PlayedGame.analysis_status == AnalysisStatus.DONE
        ).order_by(PlayedGame.finished_at.desc()).limit(10).all()
        
        if not recent_games:
            return DifficultyLevel.beginner
            
        wins = sum(1 for g in recent_games if g.result == GameResult.white_win and g.player_color == "white")
        wins += sum(1 for g in recent_games if g.result == GameResult.black_win and g.player_color == "black")
        
        win_rate = wins / len(recent_games)
        
        # Get current stats to find most played difficulty
        stats = db.query(UserStats).filter(UserStats.user_id == user_id).order_by(UserStats.games_played.desc()).first()
        current_diff = stats.difficulty if stats else DifficultyLevel.beginner
        
        levels = list(DifficultyLevel)
        current_idx = levels.index(current_diff)
        
        if win_rate > 0.7 and current_idx < len(levels) - 1:
            return levels[current_idx + 1]
        elif win_rate < 0.3 and current_idx > 0:
            return levels[current_idx - 1]
            
        return current_diff

    async def sync_external_games(self, db: Session, user_id: str, chess_com_username: str):
        """
        Sync games from Chess.com for a user.
        Note: This is a complex operation that usually involves background workers.
        For now, we'll implement the logic to fetch and store metadata.
        """
        archives = await external_api_service.get_chess_com_archives(chess_com_username)
        if not archives:
            return 0
            
        # Limit to most recent archive for now to avoid overloading
        recent_archive = archives[-1]
        games = await external_api_service.get_chess_com_games(recent_archive)
        
        # In a real implementation, we would check for duplicates and queue analysis
        # For this sprint, we'll just log the findings
        logger.info(f"Found {len(games)} games for {chess_com_username} in {recent_archive}")
        return len(games)

# Singleton
user_service = UserService()
