"""
Background worker tasks for async game analysis
Compatible with RQ (Redis Queue)
"""

import sys
import os
import logging

# Add parent directory to path for imports
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../../..')))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from backend.app.models import (
    Game, Analysis, AnalysisStatus, PlayedGame, PlayedGameAnalysis, 
    GameResult, PersonalizedPuzzle, GamePhase
)
from backend.app.services.engine_service import EngineService
from backend.app.services.user_service import user_service
from backend.app.database import DATABASE_URL

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Create separate engine and session for worker
worker_engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False} if "sqlite" in DATABASE_URL else {})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=worker_engine)


def get_worker_db():
    """Get database session for worker"""
    return SessionLocal()


def analyze_game_task(game_id: str):
    """
    Background task: Analyze a chess game with enhanced multi-depth analysis
    
    This runs in a separate worker process
    """
    db = get_worker_db()
    
    try:
        logger.info(f"Worker started analyzing game {game_id}")
        
        # Fetch game from database
        game = db.query(Game).filter(Game.id == game_id).first()
        if not game:
            logger.error(f"Game {game_id} not found")
            return {"error": "Game not found"}
        
        # Update status to RUNNING
        game.analysis_status = AnalysisStatus.RUNNING
        db.commit()
        logger.info(f"Game {game_id} status updated to RUNNING")
        
        # Initialize enhanced engine service
        engine_service = EngineService()
        logger.info(f"Engine service initialized with adaptive depth analysis")
        
        # Run ENHANCED analysis with multi-depth
        logger.info(f"Starting enhanced analysis for game {game_id}...")
        analyses_data = engine_service.analyze_game(game.pgn)
        logger.info(f"Analysis complete! Processed {len(analyses_data)} moves")
        
        # Delete old analyses
        db.query(Analysis).filter(Analysis.game_id == game_id).delete()
        db.commit()
        
        # Save new analyses with enhanced fields
        for analysis_data in analyses_data:
            analysis = Analysis(
                game_id=game_id,
                move_no=analysis_data["move_no"],
                fen=analysis_data["fen"],
                player_move=analysis_data["player_move"],
                best_move=analysis_data.get("best_move"),
                eval_before=analysis_data.get("eval_before"),
                eval_after=analysis_data.get("eval_after"),
                eval_loss=analysis_data.get("eval_loss"),
                accuracy=analysis_data.get("accuracy"),
                move_quality=analysis_data.get("move_quality", "good"),
                mistake_type=analysis_data.get("mistake_type", "none"),
                game_phase=analysis_data.get("game_phase", "middlegame"),
                # NEW: Enhanced fields
                position_type=analysis_data.get("position_type"),
                complexity_score=analysis_data.get("complexity_score"),
                analysis_depth=analysis_data.get("analysis_depth"),
                is_book_move=analysis_data.get("is_book_move", 0),
                is_critical_moment=analysis_data.get("is_critical_moment", 0),
                top_moves=analysis_data.get("top_moves"),
                master_moves=analysis_data.get("master_moves"),
                comment=analysis_data.get("comment")
            )
            db.add(analysis)
        
        db.commit()
        logger.info(f"Saved {len(analyses_data)} enhanced analysis records")
        
        # Calculate summary statistics
        summary = engine_service.calculate_summary(analyses_data)
        
        # Update game with accuracy and tilt detection
        game.white_accuracy = summary.get("white_accuracy")
        game.black_accuracy = summary.get("black_accuracy")
        game.tilt_detected = 1 if summary.get("tilt_detected") else 0
        game.analysis_status = AnalysisStatus.DONE
        db.commit()
        
        # NEW: Extract and save personalized puzzles from blunders
        try:
            puzzles_data = engine_service.extract_puzzles(analyses_data, game.user_id, game_id)
            for p_data in puzzles_data:
                # Convert string phase to Enum if needed
                phase = p_data["game_phase"]
                if isinstance(phase, str):
                    try:
                        phase = GamePhase(phase.lower())
                    except:
                        phase = GamePhase.MIDDLEGAME
                
                puzzle = PersonalizedPuzzle(
                    user_id=p_data["user_id"],
                    game_id=p_data["game_id"],
                    fen=p_data["fen"],
                    player_move=p_data["player_move"],
                    best_move=p_data["best_move"],
                    eval_loss=p_data["eval_loss"],
                    game_phase=phase,
                    motif_type=p_data["motif_type"]
                )
                db.add(puzzle)
            db.commit()
            if puzzles_data:
                logger.info(f"Generated {len(puzzles_data)} personalized puzzles for user {game.user_id}")
        except Exception as pe:
            logger.warning(f"Failed to generate puzzles: {pe}")
        logger.info(f"   White: {summary.get('white_accuracy')}%, Black: {summary.get('black_accuracy')}%")
        logger.info(f"   Book deviations: {summary.get('book_deviations', 0)}")
        logger.info(f"   Missed tactics: {summary.get('missed_tactics', 0)}")
        logger.info(f"   Strategic errors: {summary.get('strategic_errors', 0)}")
        if summary.get("tilt_detected"):
            logger.info(f"   âš ï¸ Tilt detected at move {summary.get('tilt_start_move')}")
        
        return {
            "success": True,
            "game_id": game_id,
            "moves_analyzed": len(analyses_data),
            "white_accuracy": summary.get("white_accuracy"),
            "black_accuracy": summary.get("black_accuracy"),
            "advanced_stats": {
                "book_deviations": summary.get("book_deviations", 0),
                "missed_tactics": summary.get("missed_tactics", 0),
                "strategic_errors": summary.get("strategic_errors", 0),
                "tilt_detected": summary.get("tilt_detected", False)
            }
        }
    
    except Exception as e:
        logger.error(f"Error analyzing game {game_id}: {str(e)}", exc_info=True)
        
        # Update game status to FAILED
        try:
            game = db.query(Game).filter(Game.id == game_id).first()
            if game:
                game.analysis_status = AnalysisStatus.FAILED
                db.commit()
        except Exception as db_error:
            logger.error(f"Could not update game status: {db_error}")
        
        return {
            "error": str(e),
            "game_id": game_id
        }
    
    finally:
        db.close()
        logger.info(f"Worker finished processing game {game_id}")


def analyze_played_game_task(game_id: str):
    """
    Background task: Analyze a played game (user vs computer)
    Stores results in PlayedGameAnalysis table and generates AI summary
    """
    db = get_worker_db()
    
    try:
        logger.info(f"Worker started analyzing played game {game_id}")
        
        # Fetch game
        game = db.query(PlayedGame).filter(PlayedGame.id == game_id).first()
        if not game:
            logger.error(f"Played game {game_id} not found")
            return {"error": "Game not found"}
        
        # Update status
        game.analysis_status = AnalysisStatus.RUNNING
        db.commit()
        logger.info(f"Played game {game_id} status updated to RUNNING")
        
        # Initialize engine
        engine_service = EngineService()
        
        # Run analysis
        logger.info(f"Starting analysis for played game {game_id}...")
        analyses_data = engine_service.analyze_game(game.pgn)
        logger.info(f"Analysis complete! Processed {len(analyses_data)} moves")
        
        # Delete old analyses
        db.query(PlayedGameAnalysis).filter(PlayedGameAnalysis.game_id == game_id).delete()
        db.commit()
        
        # Separate player and computer moves
        player_moves = []
        computer_moves = []
        
        for analysis_data in analyses_data:
            # Determine if this is player's move or computer's move
            move_no = analysis_data["move_no"]
            is_player_move = (
                (game.player_color == "white" and move_no % 2 == 1) or
                (game.player_color == "black" and move_no % 2 == 0)
            )
            
            if is_player_move:
                player_moves.append(analysis_data)
            else:
                computer_moves.append(analysis_data)
            
            # Save analysis
            analysis = PlayedGameAnalysis(
                game_id=game_id,
                move_no=analysis_data["move_no"],
                fen=analysis_data["fen"],
                player_move=analysis_data["player_move"],
                best_move=analysis_data.get("best_move"),
                eval_before=analysis_data.get("eval_before"),
                eval_after=analysis_data.get("eval_after"),
                eval_loss=analysis_data.get("eval_loss"),
                accuracy=analysis_data.get("accuracy"),
                move_quality=analysis_data.get("move_quality", "good"),
                mistake_type=analysis_data.get("mistake_type", "none"),
                game_phase=analysis_data.get("game_phase", "middlegame"),
                is_critical_moment=analysis_data.get("is_critical_moment", 0),
                top_moves=analysis_data.get("top_moves"),
                master_moves=analysis_data.get("master_moves"),
                comment=analysis_data.get("comment")
            )
            db.add(analysis)
        
        db.commit()
        logger.info(f"Saved {len(analyses_data)} analysis records")
        
        # Calculate player statistics
        player_accuracies = [m.get("accuracy", 0) for m in player_moves]
        player_accuracy = sum(player_accuracies) / len(player_accuracies) if player_accuracies else 0
        
        computer_accuracies = [m.get("accuracy", 0) for m in computer_moves]
        computer_accuracy = sum(computer_accuracies) / len(computer_accuracies) if computer_accuracies else 0
        
        # Count mistakes (player only)
        blunders = sum(1 for m in player_moves if m.get("move_quality") == "blunder")
        mistakes = sum(1 for m in player_moves if m.get("move_quality") == "mistake")
        inaccuracies = sum(1 for m in player_moves if m.get("move_quality") == "inaccuracy")
        best_moves = sum(1 for m in player_moves if m.get("move_quality") == "best")
        
        # Update game with statistics
        game.player_accuracy = round(player_accuracy, 1)
        game.computer_accuracy = round(computer_accuracy, 1)
        game.blunders = blunders
        game.mistakes = mistakes
        game.inaccuracies = inaccuracies
        game.best_moves = best_moves
        
        # Generate AI summary using LLM
        try:
            import asyncio
            from backend.app.services.llm_service import llm_service
            
            # Build summary data
            summary_data = {
                "difficulty": game.difficulty.value,
                "player_color": game.player_color,
                "result": game.result.value,
                "player_accuracy": player_accuracy,
                "computer_accuracy": computer_accuracy,
                "blunders": blunders,
                "mistakes": mistakes,
                "inaccuracies": inaccuracies,
                "best_moves": best_moves,
                "key_mistakes": [
                    {
                        "move_no": m["move_no"],
                        "player_move": m["player_move"],
                        "best_move": m.get("best_move"),
                        "eval_loss": m.get("eval_loss", 0),
                        "game_phase": m.get("game_phase", "middlegame")
                    }
                    for m in player_moves
                    if m.get("move_quality") in ["blunder", "mistake"]
                ][:3]  # Top 3 mistakes
            }
            
            # Generate summary
            prompt = llm_service.build_played_game_summary_prompt(summary_data)
            game_summary = asyncio.run(
                llm_service.generate_response(prompt, llm_service.get_system_prompt())
            )
            
            game.game_summary = game_summary
            logger.info(f"Generated AI summary for game {game_id}")
        except Exception as llm_error:
            logger.warning(f"Could not generate AI summary: {llm_error}")
            game.game_summary = "Analysis complete. AI summary generation failed."
        
        # Update user stats with accuracy
        from backend.app.models import UserStats
        stats = db.query(UserStats).filter(
            UserStats.user_id == game.user_id,
            UserStats.difficulty == game.difficulty
        ).first()
        
        if stats:
            # Update average accuracy
            avg_acc = stats.average_accuracy or 0.0
            g_played = stats.games_played or 1 # The current game is already counted
            
            # If it's the first game or accuracy was 0, just use current accuracy
            if g_played <= 1:
                stats.average_accuracy = round(player_accuracy, 1)
            else:
                total_accuracy = (avg_acc * (g_played - 1) + player_accuracy)
                stats.average_accuracy = round(total_accuracy / g_played, 1)
            
            # Update best accuracy
            best_acc = stats.best_accuracy or 0.0
            if player_accuracy > best_acc:
                stats.best_accuracy = round(player_accuracy, 1)
            
            # Update mistake counts
            stats.total_blunders = (stats.total_blunders or 0) + blunders
            stats.total_mistakes = (stats.total_mistakes or 0) + mistakes
            
            # NEW: Update internal ELO rating
            estimated_elo = summary.get("estimated_elo", 1200.0)
            user_service.update_user_elo(db, game.user_id, estimated_elo)
            
            db.commit()
            logger.info(f"Updated user stats/ELO with accuracy: {player_accuracy:.1f}%, ELO: {estimated_elo}")
        
        game.analysis_status = AnalysisStatus.DONE
        db.commit()
        
        # NEW: Extract and save personalized puzzles from blunders
        try:
            puzzles_data = engine_service.extract_puzzles(analyses_data, game.user_id, game_id)
            for p_data in puzzles_data:
                phase = p_data["game_phase"]
                if isinstance(phase, str):
                    try:
                        phase = GamePhase(phase.lower())
                    except:
                        phase = GamePhase.MIDDLEGAME

                puzzle = PersonalizedPuzzle(
                    user_id=p_data["user_id"],
                    game_id=p_data["game_id"],
                    fen=p_data["fen"],
                    player_move=p_data["player_move"],
                    best_move=p_data["best_move"],
                    eval_loss=p_data["eval_loss"],
                    game_phase=phase,
                    motif_type=p_data["motif_type"]
                )
                db.add(puzzle)
            db.commit()
            if puzzles_data:
                logger.info(f"Generated {len(puzzles_data)} puzzles from played game {game_id}")
        except Exception as pe:
            logger.warning(f"Failed to generate puzzles from played game: {pe}")
        logger.info(f"   Player accuracy: {player_accuracy:.1f}%")
        logger.info(f"   Computer accuracy: {computer_accuracy:.1f}%")
        logger.info(f"   Mistakes: {blunders} blunders, {mistakes} mistakes, {inaccuracies} inaccuracies")
        
        return {
            "success": True,
            "game_id": game_id,
            "player_accuracy": player_accuracy,
            "computer_accuracy": computer_accuracy,
            "blunders": blunders,
            "mistakes": mistakes,
            "inaccuracies": inaccuracies
        }
    
    except Exception as e:
        logger.error(f"Error analyzing played game {game_id}: {str(e)}", exc_info=True)
        
        try:
            game = db.query(PlayedGame).filter(PlayedGame.id == game_id).first()
            if game:
                game.analysis_status = AnalysisStatus.FAILED
                db.commit()
        except Exception as db_error:
            logger.error(f"Could not update game status: {db_error}")
        
        return {
            "error": str(e),
            "game_id": game_id
        }
    
    finally:
        db.close()
        logger.info(f"Worker finished processing played game {game_id}")