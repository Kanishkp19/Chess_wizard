from typing import List
from fastapi import FastAPI, Depends, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session
import logging
from rq.job import Job

from .database import get_db, init_db
from .schemas import (
    GameUpload, 
    GameUploadResponse, 
    GameResponse,
    ChatRequest,
    ChatResponse,
    MistakeExplanationRequest,
    GameSummaryRequest,
    AnalysisStatusResponse,
    JobStatusResponse,
    PersonalizedPuzzleResponse,
    PuzzleSolveRequest,
)
from .services.game_service import GameService
from .services.game_play_service import GamePlayService
from .services.llm_service import llm_service
from .core.redis_config import redis_manager
from .models import AnalysisStatus, DifficultyLevel, UserStats
from .services.user_service import user_service
from .services.external_api_service import external_api_service

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title="AI Chess Coach API", version="3.0.0")

# CORS configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # In production, specify exact origins
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Initialize database on startup
@app.on_event("startup")
async def startup_event():
    init_db()
    logger.info("✓ Database initialized")
    
    # Check Redis health
    try:
        redis_healthy = redis_manager.is_healthy()
        if redis_healthy:
            logger.info(f"✓ Redis connected - Queue ready")
        else:
            logger.warning("⚠ Redis not available - using synchronous analysis")
    except Exception as e:
        logger.warning(f"⚠ Redis connection failed: {e}")
    
    # Check Ollama health
    ollama_healthy = await llm_service.check_ollama_health()
    if ollama_healthy:
        logger.info(f"✓ Ollama connected - Model: {llm_service.model}")
    else:
        logger.warning("⚠ Ollama not available - AI coaching features will be limited")


game_service = GameService()


@app.get("/")
def root():
    return {
        "message": "AI Chess Coach API",
        "version": "3.0.0",
        "features": ["stockfish_analysis", "ollama_coaching", "async_workers"],
        "llm_model": llm_service.model
    }


@app.post("/games/upload", response_model=GameUploadResponse)
def upload_game(game_data: GameUpload, db: Session = Depends(get_db)):
    """Upload a new chess game"""
    try:
        game = game_service.create_game(db, game_data)
        return GameUploadResponse(game_id=game.id, status="created")
    except Exception as e:
        logger.error(f"Error uploading game: {e}")
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/games/{game_id}/analyze")
def analyze_game(game_id: str, db: Session = Depends(get_db)):
    """
    Trigger analysis for a game (async with Redis queue)
    Falls back to synchronous if Redis is unavailable
    """
    game = game_service.get_game(db, game_id)
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")

    # Try async analysis with Redis
    try:
        if redis_manager.is_healthy():
            # Import here to avoid issues if redis is not available
            from .workers.tasks import analyze_game_task
            
            # Update status to queued
            game_service.update_analysis_status(db, game_id, AnalysisStatus.queued)
            
            # Enqueue job
            job = redis_manager.queue.enqueue(
                analyze_game_task,
                game_id,
                job_timeout=1800,  # 30 minutes for long games
                result_ttl=3600
            )
            
            logger.info(f"Game {game_id} queued for analysis - Job ID: {job.id}")
            
            return {
                "game_id": game_id,
                "status": "queued",
                "job_id": job.id,
                "message": "Analysis queued. Use /analysis/{game_id}/status to check progress."
            }
    except Exception as e:
        logger.warning(f"Redis queue failed, falling back to sync: {e}")
    
    # Fallback to synchronous analysis
    logger.info(f"Running synchronous analysis for game {game_id}")
    from .workers.tasks import analyze_game_task
    result = analyze_game_task(game_id)
    
    return {
        "game_id": game_id,
        "status": "complete",
        "message": "Analysis complete (synchronous mode)"
    }


@app.get("/games/{game_id}", response_model=GameResponse)
def get_game(game_id: str, db: Session = Depends(get_db)):
    """Get game details with analysis"""
    game_response = game_service.get_game_response(db, game_id)
    if not game_response:
        raise HTTPException(status_code=404, detail="Game not found")

    return game_response


@app.get("/analysis/{game_id}/status", response_model=AnalysisStatusResponse)
def get_analysis_status(game_id: str, db: Session = Depends(get_db)):
    """
    Get the current analysis status for a game
    """
    game = game_service.get_game(db, game_id)
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")

    # Calculate progress based on status
    progress = None
    message = None
    
    if game.analysis_status == AnalysisStatus.none:
        progress = 0
        message = "Not started"
    elif game.analysis_status == AnalysisStatus.queued:
        progress = 10
        message = "Waiting in queue..."
    elif game.analysis_status == AnalysisStatus.RUNNING:
        progress = 50
        message = "Analyzing with Stockfish..."
    elif game.analysis_status == AnalysisStatus.DONE:
        progress = 100
        message = "Analysis complete"
    elif game.analysis_status == AnalysisStatus.FAILED:
        progress = 0
        message = "Analysis failed"

    return AnalysisStatusResponse(
        game_id=game_id,
        status=game.analysis_status,
        progress=progress,
        message=message
    )


@app.get("/jobs/{job_id}/status", response_model=JobStatusResponse)
def get_job_status(job_id: str):
    """
    Get the status of a specific RQ job
    """
    try:
        if not redis_manager.is_healthy():
            raise HTTPException(status_code=503, detail="Redis not available")
        
        job = Job.fetch(job_id, connection=redis_manager.connection)
        
        return JobStatusResponse(
            job_id=job_id,
            status=job.get_status(),
            result=job.result if job.is_finished else None,
            error=str(job.exc_info) if job.is_failed else None
        )
    except Exception as e:
        raise HTTPException(status_code=404, detail=f"Job not found: {str(e)}")


@app.post("/chat", response_model=ChatResponse)
async def chat_with_tutor(request: ChatRequest, db: Session = Depends(get_db)):
    """
    Chat with the AI chess tutor (using Llama 3.1:8b)
    Can be general or specific to a game/move
    """
    try:
        # Check if Ollama is available
        if not await llm_service.check_ollama_health():
            raise HTTPException(
                status_code=503,
                detail="AI coach is offline. Please ensure Ollama is running with llama3.1:8b model."
            )

        # If asking about a specific move
        if request.game_id and request.move_number is not None:
            # Try regular games first
            game_response = game_service.get_game_response(db, request.game_id)
            
            # If not found, try played games
            if not game_response:
                played_game = game_play_service.get_game(db, request.game_id)
                if played_game:
                    # Map played game to a format expected by the prompt
                    annotations = []
                    for a in played_game.analyses:
                        annotations.append(a)
                    
                    # Create a temporary object with annotations
                    # (Quick fix to avoid major refactoring while ensuring logic works)
                    class MockResponse:
                        def __init__(self, annotations):
                            self.annotations = annotations
                    game_response = MockResponse(annotations)
            
            if not game_response:
                raise HTTPException(status_code=404, detail="Game not found")

            # Find the specific move
            if request.move_number < 1 or request.move_number > len(game_response.annotations):
                raise HTTPException(status_code=400, detail="Invalid move number")

            analysis = game_response.annotations[request.move_number - 1]
            
            # Build context-aware prompt using GM Persona
            if "why" in request.message.lower() or "explain" in request.message.lower():
                import json
                master_data = None
                if hasattr(analysis, "master_moves") and analysis.master_moves:
                    try:
                        master_moves_list = json.loads(analysis.master_moves)
                        master_data = {"moves": master_moves_list}
                    except:
                        pass
                
                prompt = llm_service.build_gm_explanation_prompt(
                    user_move=analysis.player_move,
                    best_move=analysis.best_move or "unknown",
                    eval_before=analysis.eval_before or 0,
                    eval_after=analysis.eval_after or 0,
                    fen=analysis.fen,
                    master_data=master_data,
                    position_type=getattr(analysis, "position_type", "positional")
                )
            else:
                prompt = llm_service.build_position_question_prompt(
                    question=request.message,
                    fen=analysis.fen,
                    move_context=f"Move {analysis.move_no}: {analysis.player_move}"
                )

            response = await llm_service.generate_response(
                prompt,
                system_prompt=llm_service.get_system_prompt()
            )

            return ChatResponse(
                reply=response,
                context=f"Move {analysis.move_no}: {analysis.player_move}"
            )

        # General game analysis
        elif request.game_id:
            # Try regular games first
            game_response = game_service.get_game_response(db, request.game_id)
            
            # If not found, try played games
            is_played_game = False
            if not game_response:
                played_game = game_play_service.get_game(db, request.game_id)
                if played_game:
                    is_played_game = True
                    # Map to format expected by prompt logic below
                    class MockResponse:
                        def __init__(self, g):
                            self.pgn = g.pgn
                            self.analysis_summary = type('obj', (object,), {
                                'acpl': 0.0, # Not directly stored in ServedGame
                                'blunders': g.blunders,
                                'mistakes': g.mistakes,
                                'inaccuracies': g.inaccuracies
                            })
                            self.annotations = g.analyses
                    game_response = MockResponse(played_game)

            if not game_response:
                raise HTTPException(status_code=404, detail="Game not found")

            if not is_played_game and not game_response.analysis_summary:
                raise HTTPException(status_code=400, detail="Game not analyzed yet")

            # Get key mistakes (blunders and mistakes only)
            key_mistakes = [
                {
                    "move_no": a.move_no,
                    "player_move": a.player_move,
                    "best_move": a.best_move,
                    "mistake_type": a.mistake_type
                }
                for a in game_response.annotations
                if a.mistake_type in ["blunder", "mistake"]
            ]

            prompt = llm_service.build_general_game_explanation_prompt(
                pgn=game_response.pgn,
                summary={
                    "acpl": game_response.analysis_summary.acpl,
                    "blunders": game_response.analysis_summary.blunders,
                    "mistakes": game_response.analysis_summary.mistakes,
                    "inaccuracies": game_response.analysis_summary.inaccuracies,
                },
                key_mistakes=key_mistakes,
            )

            response = await llm_service.generate_response(
                prompt,
                system_prompt=llm_service.get_system_prompt()
            )

            return ChatResponse(
                reply=response,
                context="Overall game analysis"
            )

        # General chess question
        else:
            prompt = f"Student's question: {request.message}\n\nProvide a helpful, educational answer as a chess coach."
            
            response = await llm_service.generate_response(
                prompt,
                system_prompt=llm_service.get_system_prompt()
            )

            return ChatResponse(reply=response)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error in chat endpoint: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/explain/mistake", response_model=ChatResponse)
async def explain_mistake(request: MistakeExplanationRequest, db: Session = Depends(get_db)):
    """
    Get AI explanation for a specific mistake (using Llama 3.1:8b)
    """
    try:
        if not await llm_service.check_ollama_health():
            raise HTTPException(
                status_code=503,
                detail="AI coach is offline. Please ensure Ollama is running with llama3.1:8b model."
            )

        # Try regular games first
        game_response = game_service.get_game_response(db, request.game_id)
        
        # If not found, try played games
        if not game_response:
            played_game = game_play_service.get_game(db, request.game_id)
            if played_game:
                class MockResponse:
                    def __init__(self, analyses):
                        self.annotations = analyses
                game_response = MockResponse(played_game.analyses)

        if not game_response:
            raise HTTPException(status_code=404, detail="Game not found")

        if request.move_number < 1 or request.move_number > len(game_response.annotations):
            raise HTTPException(status_code=400, detail="Invalid move number")

        analysis = game_response.annotations[request.move_number - 1]

        import json
        master_data = None
        if hasattr(analysis, "master_moves") and analysis.master_moves:
            try:
                master_moves_list = json.loads(analysis.master_moves)
                master_data = {"moves": master_moves_list}
            except:
                pass

        prompt = llm_service.build_gm_explanation_prompt(
            user_move=analysis.player_move,
            best_move=analysis.best_move or "unknown",
            eval_before=analysis.eval_before or 0.0,
            eval_after=analysis.eval_after or 0.0,
            fen=analysis.fen,
            master_data=master_data,
            position_type=getattr(analysis, "position_type", "positional")
        )

        response = await llm_service.generate_response(
            prompt,
            system_prompt=llm_service.get_system_prompt()
        )

        return ChatResponse(
            reply=response,
            context=f"Move {analysis.move_no}: {analysis.player_move}"
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error explaining mistake: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/explain/game", response_model=ChatResponse)
async def explain_game(request: GameSummaryRequest, db: Session = Depends(get_db)):
    """
    Get overall AI coaching feedback for the entire game (using Llama 3.1:8b)
    """
    try:
        if not await llm_service.check_ollama_health():
            raise HTTPException(
                status_code=503,
                detail="AI coach is offline. Please ensure Ollama is running with llama3.1:8b model."
            )

        # Try regular games first
        game_response = game_service.get_game_response(db, request.game_id)
        
        # If not found, try played games
        if not game_response:
            played_game = game_play_service.get_game(db, request.game_id)
            if played_game:
                class MockResponse:
                    def __init__(self, g):
                        self.pgn = g.pgn
                        self.analysis_summary = type('obj', (object,), {
                            'acpl': 0.0,
                            'blunders': g.blunders,
                            'mistakes': g.mistakes,
                            'inaccuracies': g.inaccuracies
                        })
                        self.annotations = g.analyses
                game_response = MockResponse(played_game)

        if not game_response:
            raise HTTPException(status_code=404, detail="Game not found")

        if not game_response.analysis_summary:
            raise HTTPException(status_code=400, detail="Game not analyzed yet")

        key_mistakes = [
            {
                "move_no": a.move_no,
                "player_move": a.player_move,
                "best_move": a.best_move,
                "mistake_type": a.mistake_type
            }
            for a in game_response.annotations
            if a.mistake_type in ["blunder", "mistake"]
        ]

        prompt = llm_service.build_general_game_explanation_prompt(
            pgn=game_response.pgn,
            summary={
                "acpl": game_response.analysis_summary.acpl,
                "blunders": game_response.analysis_summary.blunders,
                "mistakes": game_response.analysis_summary.mistakes,
                "inaccuracies": game_response.analysis_summary.inaccuracies,
            },
            key_mistakes=key_mistakes,
        )

        response = await llm_service.generate_response(
            prompt,
            system_prompt=llm_service.get_system_prompt()
        )

        return ChatResponse(
            reply=response,
            context="Overall game coaching"
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error explaining game: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/health")
async def health_check():
    ollama_status = await llm_service.check_ollama_health()
    redis_status = False
    try:
        redis_status = redis_manager.is_healthy()
    except:
        pass
    
    return {
        "status": "healthy",
        "ollama": "connected" if ollama_status else "offline",
        "model": llm_service.model if ollama_status else None,
        "redis": "connected" if redis_status else "offline",
        "workers": "available" if redis_status else "synchronous_mode"
    }


# ===== GAME HISTORY ENDPOINTS =====

game_play_service = GamePlayService()


from .models import TimeControl, GameResult
from .schemas import StartGameRequest, MakeMoveRequest, FinishGameRequest


@app.post("/play/start")
def start_game(
    request: StartGameRequest,
    db: Session = Depends(get_db)
):
    """
    Start a new game against the computer
    """
    try:
        if request.player_color not in ["white", "black"]:
            raise HTTPException(status_code=400, detail="player_color must be 'white' or 'black'")
        
        game, computer_move = game_play_service.create_game(
            db=db,
            user_id=request.user_id,
            difficulty=request.difficulty,
            time_control=request.time_control,
            player_color=request.player_color
        )
        
        return {
            "game_id": game.id,
            "fen": game.current_fen,
            "player_color": request.player_color,
            "difficulty": request.difficulty.value,
            "computer_move": computer_move
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error starting game: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/play/move")
def make_move(
    request: MakeMoveRequest,
    db: Session = Depends(get_db)
):
    """
    Make a move in an ongoing game
    """
    try:
        computer_move, new_fen, game_over, result = game_play_service.make_move(
            db=db,
            game_id=request.game_id,
            move_uci=request.move
        )
        
        response = {
            "fen": new_fen,
            "computer_move": computer_move,
            "game_over": game_over,
            "result": result.value if result else None
        }
        
        return response
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Error making move: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/play/finish")
def finish_game(
    request: FinishGameRequest,
    db: Session = Depends(get_db)
):
    """
    Manually finish a game (resignation, timeout, etc.)
    """
    try:
        game = game_play_service.finish_game(db, request.game_id, request.result)
        
        return {
            "game_id": game.id,
            "result": game.result.value,
            "finished_at": game.finished_at.isoformat() if game.finished_at else None
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Error finishing game: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/play/games/{user_id}")
def get_game_history(
    user_id: str,
    limit: int = 50,
    difficulty: str = None,
    db: Session = Depends(get_db)
):
    """
    Get game history for a user with optional filtering
    """
    try:
        # Convert difficulty string to enum if provided
        difficulty_enum = None
        if difficulty:
            try:
                difficulty_enum = DifficultyLevel(difficulty)
            except ValueError:
                raise HTTPException(
                    status_code=400,
                    detail=f"Invalid difficulty: {difficulty}. Must be one of: beginner, intermediate, advanced, expert, master"
                )
        
        games = game_play_service.get_recent_games(
            db=db,
            user_id=user_id,
            limit=limit,
            difficulty=difficulty_enum
        )
        
        return {"games": games}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting game history: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/play/stats/{user_id}")
def get_user_stats(
    user_id: str,
    difficulty: str = None,
    db: Session = Depends(get_db)
):
    """
    Get user statistics for played games (Updated for Sprint 1)
    """
    try:
        difficulty_enum = None
        if difficulty:
            try:
                difficulty_enum = DifficultyLevel(difficulty)
            except ValueError:
                raise HTTPException(
                    status_code=400,
                    detail=f"Invalid difficulty: {difficulty}"
                )
        
        stats = game_play_service.get_user_stats(db, user_id, difficulty_enum)
        
        # stats is a list or a single object depending on if difficulty is provided.
        # game_play_service.get_user_stats already returns a formatted response in some versions.
        # Let's ensure it includes our new fields.
        return stats
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting user stats: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ===== SPRINT 1: NEW ENDPOINTS =====

@app.get("/user/{user_id}/recommendation")
def get_difficulty_recommendation(user_id: str, db: Session = Depends(get_db)):
    """Get adaptive difficulty recommendation based on recent performance"""
    recommendation = user_service.get_adaptive_recommendation(db, user_id)
    return {"user_id": user_id, "recommended_difficulty": recommendation.value}


@app.post("/user/{user_id}/sync-chess-com")
async def sync_chess_com(user_id: str, username: str, db: Session = Depends(get_db)):
    """Sync games from Chess.com for a user"""
    try:
        # First, update the user profile with the username
        stats = db.query(UserStats).filter(UserStats.user_id == user_id).all()
        for stat in stats:
            stat.chess_com_username = username
        db.commit()
        
        sync_count = await user_service.sync_external_games(db, user_id, username)
        return {
            "user_id": user_id,
            "chess_com_username": username,
            "status": "success",
            "games_found": sync_count,
            "message": f"Successfully pulled metadata for {sync_count} games from Chess.com"
        }
    except Exception as e:
        logger.error(f"Sync failed: {e}")
        raise HTTPException(status_code=500, detail=f"Sync failed: {str(e)}")


@app.get("/opening/explorer")
async def opening_explorer(fen: str, type: str = "master"):
    """Expose Lichess Opening Explorer statistics"""
    stats = await external_api_service.get_opening_stats(fen, play_type=type)
    if not stats:
        raise HTTPException(status_code=404, detail="No opening data found for this position")
    return stats


# ===== SPRINT 3: PERSONALIZED PUZZLES =====

@app.get("/puzzles/{user_id}", response_model=List[PersonalizedPuzzleResponse])
def get_personal_puzzles(user_id: str, limit: int = 20, db: Session = Depends(get_db)):
    """Fetch unsolved personalized puzzles for a user"""
    puzzles = game_play_service.get_personal_puzzles(db, user_id, limit)
    return puzzles


@app.get("/puzzles/item/{puzzle_id}", response_model=PersonalizedPuzzleResponse)
def get_puzzle(puzzle_id: int, db: Session = Depends(get_db)):
    """Fetch a specific puzzle by ID"""
    puzzle = game_play_service.get_puzzle(db, puzzle_id)
    if not puzzle:
        raise HTTPException(status_code=404, detail="Puzzle not found")
    return puzzle


@app.post("/puzzles/item/{puzzle_id}/solve")
def solve_puzzle(puzzle_id: int, request: PuzzleSolveRequest, db: Session = Depends(get_db)):
    """Submit a solution to a puzzle"""
    is_correct, puzzle = game_play_service.solve_puzzle(db, puzzle_id, request.move)
    if puzzle is None:
        raise HTTPException(status_code=404, detail="Puzzle not found")
    
    return {
        "is_correct": is_correct,
        "puzzle_id": puzzle_id,
        "best_move": puzzle.best_move if is_correct else None
    }


@app.get("/play/game/{game_id}")
def get_played_game(game_id: str, db: Session = Depends(get_db)):
    """
    Get a single played game with full details including analysis
    """
    try:
        game = game_play_service.get_game(db, game_id)
        if not game:
            raise HTTPException(status_code=404, detail="Game not found")
        
        # Build annotations list from game analyses
        annotations = []
        if game.analyses:
            for a in game.analyses:
                annotations.append({
                    "move_no": a.move_no,
                    "player_move": a.player_move,
                    "best_move": a.best_move,
                    "eval_before": a.eval_before,
                    "eval_after": a.eval_after,
                    "mistake_type": a.mistake_type.value if a.mistake_type else "none",
                    "move_quality": a.move_quality.value if a.move_quality else "good",
                    "accuracy": a.accuracy,
                    "eval_loss": a.eval_loss,
                    "game_phase": a.game_phase.value if a.game_phase else None,
                    "fen": a.fen,
                    "comment": a.comment,
                    "is_critical_moment": a.is_critical_moment,
                })
        
        return {
            "game_id": game.id,
            "user_id": game.user_id,
            "difficulty": game.difficulty.value,
            "time_control": game.time_control.value,
            "player_color": game.player_color,
            "pgn": game.pgn,
            "result": game.result.value,
            "created_at": game.created_at.isoformat(),
            "finished_at": game.finished_at.isoformat() if game.finished_at else None,
            "analysis_status": game.analysis_status.value,
            "player_accuracy": game.player_accuracy,
            "computer_accuracy": game.computer_accuracy,
            "blunders": game.blunders,
            "mistakes": game.mistakes,
            "inaccuracies": game.inaccuracies,
            "best_moves": game.best_moves,
            "game_summary": game.game_summary,
            "improvement_tips": game.improvement_tips,
            "annotations": annotations,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting played game: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/play/game/{game_id}/analyze")
def analyze_played_game(game_id: str, db: Session = Depends(get_db)):
    """
    Trigger analysis for a played game (async with Redis queue)
    """
    game = game_play_service.get_game(db, game_id)
    if not game:
        raise HTTPException(status_code=404, detail="Played game not found")

    # Try async analysis with Redis
    try:
        if redis_manager.is_healthy():
            from .workers.tasks import analyze_played_game_task
            
            # Update status to queued
            game.analysis_status = AnalysisStatus.queued
            db.commit()
            
            # Enqueue job
            job = redis_manager.queue.enqueue(
                analyze_played_game_task,
                game_id,
                job_timeout=1800,
                result_ttl=3600
            )
            
            logger.info(f"Played game {game_id} queued for analysis - Job ID: {job.id}")
            return {"status": "queued", "job_id": job.id}
        else:
            # Synchronous fallback if Redis is down
            from .workers.tasks import analyze_played_game_task
            logger.info(f"Redis unavailable, running analysis SYNCHRONOUSLY for played game {game_id}")
            result = analyze_played_game_task(game_id)
            return {"status": "done", "result": result}
            
    except Exception as e:
        logger.error(f"Error triggering analysis for played game {game_id}: {e}")
        # Final fallback: try synchronous if async fails
        try:
            from .workers.tasks import analyze_played_game_task
            result = analyze_played_game_task(game_id)
            return {"status": "done", "result": result}
        except Exception as e2:
            logger.error(f"Critical analysis failure: {e2}")
            raise HTTPException(status_code=500, detail=f"Analysis failed: {str(e2)}")