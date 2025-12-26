"""
Service for playing chess games against the computer
Manages game state, makes computer moves, evaluates positions
"""

import chess
import chess.engine
import chess.pgn
from typing import Optional, Tuple, Dict, List
from sqlalchemy.orm import Session
import os
import logging
from datetime import datetime
from io import StringIO

from ..models import PlayedGame, UserStats, DifficultyLevel, TimeControl, GameResult, AnalysisStatus, PersonalizedPuzzle, PerformanceHistory

logger = logging.getLogger(__name__)


class GamePlayService:
    """Handle playing games against Stockfish"""
    
    # ELO to Stockfish skill level mapping
    # ELO to Stockfish skill level mapping
    DIFFICULTY_SETTINGS = {
        DifficultyLevel.beginner: {"elo": 800, "skill_level": 0, "depth": 1, "time_ms": 10, "limit": False},
        DifficultyLevel.intermediate: {"elo": 1200, "skill_level": 5, "depth": 5, "time_ms": 50, "limit": False},
        DifficultyLevel.advanced: {"elo": 1600, "skill_level": 10, "depth": 10, "time_ms": 100, "limit": True},
        DifficultyLevel.expert: {"elo": 2000, "skill_level": 15, "depth": 15, "time_ms": 300, "limit": True},
        DifficultyLevel.master: {"elo": 2400, "skill_level": 20, "depth": 22, "time_ms": 1000, "limit": False},
    }
    
    # Time controls in seconds
    TIME_CONTROLS = {
        TimeControl.bullet: 60,
        TimeControl.blitz: 300,
        TimeControl.rapid: 600,
        TimeControl.classical: 1800,
        TimeControl.unlimited: None,
    }
    
    def __init__(self):
        self.stockfish_path = os.getenv("STOCKFISH_PATH", "/opt/homebrew/bin/stockfish")
        
    def create_game(
        self, 
        db: Session, 
        user_id: str,
        difficulty: DifficultyLevel,
        time_control: TimeControl,
        player_color: str
    ) -> Tuple[PlayedGame, Optional[str]]:
        """
        Create a new game and make computer's first move if player is black
        
        Returns: (game, computer_first_move_uci)
        """
        # Create game record
        game = PlayedGame(
            user_id=user_id,
            difficulty=difficulty,
            time_control=time_control,
            player_color=player_color,
            pgn="",  # Will be updated as game progresses
            current_fen=chess.STARTING_FEN,
            result=GameResult.ongoing
        )
        
        db.add(game)
        db.commit()
        db.refresh(game)
        
        logger.info(f"Created game {game.id} for {user_id} - {difficulty.value} difficulty, player is {player_color}")
        
        # If player is black, make computer's first move
        computer_move = None
        if player_color == "black":
            board = chess.Board()
            computer_move = self._make_computer_move(board, difficulty)
            if computer_move:
                board.push(computer_move)
                game.current_fen = board.fen()
                game.pgn = self._board_to_pgn(board)
                db.commit()
                logger.info(f"Computer (White) played opening move: {computer_move.uci()}")
        
        return game, computer_move.uci() if computer_move else None
    
    def make_move(
        self,
        db: Session,
        game_id: str,
        move_uci: str
    ) -> Tuple[Optional[str], str, bool, Optional[GameResult]]:
        """
        Process player's move and generate computer response
        
        Returns: (computer_move_uci, new_fen, game_over, result)
        """
        game = db.query(PlayedGame).filter(PlayedGame.id == game_id).first()
        if not game:
            raise ValueError("Game not found")
        
        if game.result != GameResult.ongoing:
            raise ValueError("Game already finished")
        
        # Load current position with full history from PGN
        if game.pgn:
            try:
                pgn_io = StringIO(game.pgn)
                chess_game = chess.pgn.read_game(pgn_io)
                board = chess_game.board()
                for move in chess_game.mainline_moves():
                    board.push(move)
                
                # Verify we are at the right FEN
                if board.fen() != game.current_fen:
                    logger.warning(f"FEN mismatch: PGN leads to {board.fen()}, but current_fen is {game.current_fen}")
                    # Fallback to current_fen if PGN is out of sync
                    board = chess.Board(game.current_fen)
            except Exception as e:
                logger.error(f"Error reconstructing board from PGN: {e}")
                board = chess.Board(game.current_fen)
        else:
            board = chess.Board(game.current_fen)
        
        # Validate and make player's move
        logger.info(f"Processing player move: {move_uci} in game {game_id}. Current FEN: {board.fen()}")
        try:
            move = None
            is_uci = False
            
            # 1. Try to parse as UCI
            try:
                move = chess.Move.from_uci(move_uci)
                is_uci = True
            except ValueError:
                # Not a valid UCI, will try SAN later
                pass
            
            # 2. If it's UCI but illegal, check for missing promotion
            if is_uci and move not in board.legal_moves:
                logger.info(f"Move {move_uci} is illegal as UCI. Checking for missing promotion...")
                
                # Try adding common promotion pieces
                for promo in ['q', 'r', 'b', 'n']:
                    try:
                        test_move = chess.Move.from_uci(move_uci + promo)
                        if test_move in board.legal_moves:
                            move = test_move
                            logger.info(f"Auto-promoted {move_uci} to {test_move.uci()}")
                            break
                    except ValueError:
                        continue
            
            # 3. If still nothing or didn't try UCI, try SAN
            if move is None or move not in board.legal_moves:
                try:
                    move = board.parse_san(move_uci)
                except ValueError:
                    # Not valid SAN either
                    if is_uci:
                        # Re-create the UCI move for the error message below
                        move = chess.Move.from_uci(move_uci)
                    else:
                        raise ValueError(f"Invalid move format: {move_uci}")

            # 4. Final check for legality
            if move not in board.legal_moves:
                # Diagnostics
                piece = board.piece_at(move.from_square) if move else None
                logger.warning(f"Move {move_uci} (parsed as {move}) remains illegal. Piece: {piece}, Turn: {board.turn}, Legal moves: {list(board.legal_moves)}")
                raise ValueError(f"Illegal move: {move_uci}")
            
            board.push(move)
            logger.info(f"Player move successful: {move.uci()}")
        except ValueError as e:
            # Re-raise ValueErrors as they are likely user errors (illegal moves)
            raise
        except Exception as e:
            logger.exception(f"Unexpected error in make_move: {e}")
            raise ValueError(f"Invalid move: {e}")
        
        # Check if game ended after player's move
        game_over, result = self._check_game_over(board)
        
        computer_move_uci = None
        if not game_over:
            # Make computer's move
            computer_move = self._make_computer_move(board, game.difficulty)
            if computer_move:
                board.push(computer_move)
                computer_move_uci = computer_move.uci()
                logger.info(f"Computer move: {computer_move_uci}")
                
                # Check if game ended after computer's move
                game_over, result = self._check_game_over(board)
        
        # Update game state
        game.current_fen = board.fen()
        game.pgn = self._board_to_pgn(board)
        
        if game_over:
            game.result = result
            game.finished_at = datetime.utcnow()
            logger.info(f"Game {game_id} finished: {result.value}")
            
            # Update user statistics
            self._update_user_stats(db, game)
        
        db.commit()
        
        return computer_move_uci, board.fen(), game_over, result
    
    def finish_game(self, db: Session, game_id: str, result: GameResult) -> PlayedGame:
        """
        Manually finish a game (e.g. timeout, resignation)
        """
        game = db.query(PlayedGame).filter(PlayedGame.id == game_id).first()
        if not game:
            raise ValueError("Game not found")
            
        if game.result != GameResult.ongoing:
            return game
            
        game.result = result
        game.finished_at = datetime.utcnow()
        
        # Update user statistics
        self._update_user_stats(db, game)
        
        db.commit()
        logger.info(f"Game {game_id} manually finished with result: {result.value}")
        return game
    
    def _make_computer_move(
        self, 
        board: chess.Board, 
        difficulty: DifficultyLevel
    ) -> Optional[chess.Move]:
        """
        Generate computer move using Stockfish at appropriate difficulty
        """
        settings = self.DIFFICULTY_SETTINGS[difficulty]
        
        try:
            with chess.engine.SimpleEngine.popen_uci(self.stockfish_path) as engine:
                # Configure Stockfish for this difficulty
                config = {
                    "Skill Level": settings["skill_level"]
                }
                
                if settings.get("limit", True):
                    config["UCI_LimitStrength"] = True
                    config["UCI_Elo"] = settings["elo"]
                else:
                    config["UCI_LimitStrength"] = False
                    # Remove UCI_Elo if present or set to something high just in case,
                    # but usually UCI_LimitStrength False ignores Elo.
                
                engine.configure(config)
                
                # Get best move at this difficulty
                result = engine.play(
                    board,
                    chess.engine.Limit(
                        depth=settings["depth"],
                        time=settings["time_ms"] / 1000.0
                    )
                )
                
                return result.move
        except Exception as e:
            logger.error(f"Error making computer move: {e}")
            # Fallback: return a random legal move
            import random
            legal_moves = list(board.legal_moves)
            return random.choice(legal_moves) if legal_moves else None
    
    
    def _check_game_over(self, board: chess.Board) -> Tuple[bool, Optional[GameResult]]:
        """
        Check if game is over and determine result
        
        Returns: (is_over, result)
        """
        if board.is_checkmate():
            # Winner is the side that just moved (caused checkmate)
            if board.turn == chess.BLACK:  # White just checkmated
                return True, GameResult.white_win
            else:
                return True, GameResult.black_win
        
        if board.is_game_over():
            return True, GameResult.draw
        
        return False, None
    
    def _board_to_pgn(self, board: chess.Board) -> str:
        """Convert board position and its full move history to PGN string"""
        game = chess.pgn.Game()
        
        # Reconstruct the entire game from the move stack
        # This assumes the board was initialized at the start OR has a move_stack 
        # that lead to the current position from the start.
        node = game
        
        # If the move stack empty but board is not at start, we should setup FEN
        if not board.move_stack and board.fen() != chess.STARTING_FEN:
            game.setup(board.fen())
        else:
            # We need to trace back to the beginning to get the full PGN if possible
            # But usually board.move_stack contains moves since the board's initial_fen.
            # If we want the FULL game, we rely on the fact that we rebuilt the board 
            # from the start in make_move.
            
            temp_board = board.copy()
            moves = []
            while temp_board.move_stack:
                moves.append(temp_board.pop())
            moves.reverse()
            
            for m in moves:
                node = node.add_main_variation(m)
        
        exporter = chess.pgn.StringExporter(headers=False, variations=False, comments=False)
        return game.accept(exporter)
    
    def _update_user_stats(self, db: Session, game: PlayedGame):
        """Update user statistics after game completion"""
        # Get or create stats record
        stats = db.query(UserStats).filter(
            UserStats.user_id == game.user_id,
            UserStats.difficulty == game.difficulty
        ).first()
        
        if not stats:
            stats = UserStats(
                user_id=game.user_id,
                difficulty=game.difficulty,
                games_played=0,
                wins=0,
                losses=0,
                draws=0
            )
            db.add(stats)
        
        # Update game count
        stats.games_played = (stats.games_played or 0) + 1
        
        # Update win/loss/draw
        is_win = (
            (game.result == GameResult.white_win and game.player_color == "white") or
            (game.result == GameResult.black_win and game.player_color == "black")
        )
        is_draw = game.result == GameResult.draw
        
        if is_win:
            stats.wins = (stats.wins or 0) + 1
        elif is_draw:
            stats.draws = (stats.draws or 0) + 1
        else:
            stats.losses = (stats.losses or 0) + 1
        
        stats.last_played = datetime.utcnow()
        
        db.commit()
        
        # Record performance history snapshot
        try:
            history = PerformanceHistory(
                user_id=game.user_id,
                game_id=game.id,
                elo_rating=stats.internal_elo_rating,
                accuracy=game.player_accuracy or 0.0,
                difficulty=game.difficulty
            )
            db.add(history)
            db.commit()
        except Exception as he:
            logger.warning(f"Failed to record performance history: {he}")
            
        logger.info(f"Updated stats for {game.user_id} at {game.difficulty.value}: {stats.wins}W-{stats.losses}L-{stats.draws}D")
    
    def get_game(self, db: Session, game_id: str) -> Optional[PlayedGame]:
        """Retrieve a played game by ID"""
        return db.query(PlayedGame).filter(PlayedGame.id == game_id).first()
    
    def get_user_stats(self, db: Session, user_id: str, difficulty: Optional[DifficultyLevel] = None) -> Dict:
        """Get user statistics"""
        if difficulty:
            stats = db.query(UserStats).filter(
                UserStats.user_id == user_id,
                UserStats.difficulty == difficulty
            ).first()
            
            if not stats:
                # Return empty stats
                return {
                    "games_played": 0,
                    "wins": 0,
                    "losses": 0,
                    "draws": 0,
                    "win_rate": 0.0
                }
            
            win_rate = (stats.wins / stats.games_played * 100) if stats.games_played > 0 else 0.0
            
            return {
                "user_id": user_id,
                "difficulty": difficulty.value,
                "games_played": stats.games_played,
                "wins": stats.wins,
                "losses": stats.losses,
                "draws": stats.draws,
                "win_rate": round(win_rate, 1),
                "average_accuracy": stats.average_accuracy,
                "best_accuracy": stats.best_accuracy,
                "total_blunders": stats.total_blunders,
                "total_mistakes": stats.total_mistakes,
                "internal_elo_rating": stats.internal_elo_rating,
                "chess_com_username": stats.chess_com_username,
                "recommended_difficulty": stats.recommended_difficulty.value if stats.recommended_difficulty else "beginner",
                "total_time_played": stats.total_time_played,
                "last_played": stats.last_played.isoformat() if stats.last_played else None
            }
        else:
            # Get all stats
            all_stats = db.query(UserStats).filter(UserStats.user_id == user_id).all()
            
            stats_by_difficulty = []
            total_games = 0
            total_wins = 0
            total_losses = 0
            total_draws = 0
            
            for stat in all_stats:
                total_games += stat.games_played
                total_wins += stat.wins
                total_losses += stat.losses
                total_draws += stat.draws
                
                win_rate = (stat.wins / stat.games_played * 100) if stat.games_played > 0 else 0.0
                
                stats_by_difficulty.append({
                    "user_id": user_id,
                    "difficulty": stat.difficulty.value,
                    "games_played": stat.games_played,
                    "wins": stat.wins,
                    "losses": stat.losses,
                    "draws": stat.draws,
                    "win_rate": round(win_rate, 1),
                    "average_accuracy": stat.average_accuracy,
                    "best_accuracy": stat.best_accuracy,
                    "total_blunders": stat.total_blunders,
                    "total_mistakes": stat.total_mistakes,
                    "internal_elo_rating": stat.internal_elo_rating,
                    "chess_com_username": stat.chess_com_username,
                    "recommended_difficulty": stat.recommended_difficulty.value if stat.recommended_difficulty else "beginner",
                    "total_time_played": stat.total_time_played,
                    "last_played": stat.last_played.isoformat() if stat.last_played else None
                })
            
            overall_win_rate = (total_wins / total_games * 100) if total_games > 0 else 0.0
            
            # Get performance history for charts
            history_records = db.query(PerformanceHistory).filter(
                PerformanceHistory.user_id == user_id
            ).order_by(PerformanceHistory.recorded_at.asc()).all()
            
            return {
                "user_id": user_id,
                "total_games": total_games,
                "total_wins": total_wins,
                "total_losses": total_losses,
                "total_draws": total_draws,
                "overall_win_rate": round(overall_win_rate, 1),
                "stats_by_difficulty": stats_by_difficulty,
                "performance_history": history_records
            }
    
    def get_recent_games(
        self, 
        db: Session, 
        user_id: str, 
        limit: int = 10,
        difficulty: Optional[DifficultyLevel] = None
    ) -> list:
        """Get recent games for a user"""
        query = db.query(PlayedGame).filter(PlayedGame.user_id == user_id)
        
        if difficulty:
            query = query.filter(PlayedGame.difficulty == difficulty)
        
        games = query.order_by(PlayedGame.created_at.desc()).limit(limit).all()
        
        return [
            {
                "game_id": g.id,
                "difficulty": g.difficulty.value,
                "result": g.result.value,
                "player_color": g.player_color,
                "player_accuracy": g.player_accuracy,
                "created_at": g.created_at.isoformat(),
                "time_control": g.time_control.value
            }
            for g in games
        ]

    def get_personal_puzzles(self, db: Session, user_id: str, limit: int = 20) -> List[PersonalizedPuzzle]:
        """Fetch unsolved personalized puzzles"""
        # Add basic check to ensure we only get unsolved puzzles
        return db.query(PersonalizedPuzzle).filter(
            PersonalizedPuzzle.user_id == user_id,
            PersonalizedPuzzle.is_solved == 0
        ).limit(limit).all()