from pydantic import BaseModel, Field
from typing import Optional, List, Dict
from datetime import datetime
from .models import (
    AnalysisStatus, MistakeType, MoveQuality, GamePhase, PositionType,
    DifficultyLevel, TimeControl, GameResult
)


# ===== ORIGINAL SCHEMAS (Uploaded Games) =====

class GameUpload(BaseModel):
    pgn: str = Field(..., description="PGN string of the chess game")
    initial_fen: Optional[str] = "startpos"
    time_control: Optional[str] = None


class AnalysisItem(BaseModel):
    move_no: int
    player_move: str
    best_move: Optional[str]
    eval_before: Optional[float]
    eval_after: Optional[float]
    
    # Enhanced fields
    mistake_type: MistakeType
    move_quality: MoveQuality
    accuracy: Optional[float]
    eval_loss: Optional[float]
    game_phase: Optional[GamePhase]
    
    # Advanced analysis
    position_type: Optional[PositionType] = None
    complexity_score: Optional[int] = None
    analysis_depth: Optional[int] = None
    is_book_move: Optional[int] = 0
    
    comment: Optional[str]
    fen: str
    is_critical_moment: Optional[int] = 0
    top_moves: Optional[str] = None
    master_moves: Optional[str] = None

    class Config:
        from_attributes = True


class AnalysisSummary(BaseModel):
    """Enhanced summary with accuracy percentages"""
    # Overall statistics
    acpl: float
    white_accuracy: float
    black_accuracy: float
    
    # Move quality counts
    blunders: int
    mistakes: int
    inaccuracies: int
    good_moves: int
    excellent_moves: int
    best_moves: int
    
    # Advanced mistake counts
    book_deviations: int = 0
    missed_tactics: int = 0
    strategic_errors: int = 0
    time_trouble_mistakes: int = 0
    
    # Phase breakdown
    opening_accuracy: Optional[float] = None
    middlegame_accuracy: Optional[float] = None
    endgame_accuracy: Optional[float] = None
    
    # Critical moments
    critical_moments: List[int] = []
    
    # AI-generated insights
    strengths: Optional[str] = None
    weaknesses: Optional[str] = None
    key_mistake_move: Optional[int] = None
    
    # Pattern detection
    tilt_detected: bool = False
    tilt_start_move: Optional[int] = None
    
    # NEW PERFORMANCE ESTIMATION
    estimated_elo: Optional[float] = None


class GameResponse(BaseModel):
    game_id: str
    pgn: str
    analysis_status: AnalysisStatus
    created_at: datetime
    
    analysis_summary: Optional[AnalysisSummary] = None
    annotations: List[AnalysisItem] = []
    game_summary: Optional[str] = None

    class Config:
        from_attributes = True


class GameUploadResponse(BaseModel):
    game_id: str
    status: str


# ===== CHAT SCHEMAS =====

class ChatRequest(BaseModel):
    message: str = Field(..., description="User's message")
    game_id: Optional[str] = None
    move_number: Optional[int] = None


class ChatResponse(BaseModel):
    reply: str
    context: Optional[str] = None


class MistakeExplanationRequest(BaseModel):
    game_id: str
    move_number: int


class GameSummaryRequest(BaseModel):
    game_id: str


class AnalysisStatusResponse(BaseModel):
    game_id: str
    status: AnalysisStatus
    progress: Optional[int] = None
    message: Optional[str] = None


class JobStatusResponse(BaseModel):
    job_id: str
    status: str
    result: Optional[dict] = None
    error: Optional[str] = None


# ===== NEW: GAMEPLAY SCHEMAS =====

class StartGameRequest(BaseModel):
    """Request to start a new game against computer"""
    user_id: str = "default_user"
    difficulty: DifficultyLevel
    time_control: TimeControl
    player_color: str = Field(..., description="'white' or 'black'")


class StartGameResponse(BaseModel):
    """Response after starting a game"""
    game_id: str
    difficulty: str
    time_control: str
    player_color: str
    current_fen: str
    computer_first_move: Optional[str] = None


class MakeMoveRequest(BaseModel):
    """Player makes a move"""
    game_id: str
    move: str = Field(..., description="Move in UCI format (e.g., 'e2e4')")


class FinishGameRequest(BaseModel):
    """Request to finish a game (timeout, resignation, etc.)"""
    game_id: str
    result: GameResult
    reason: Optional[str] = "manual"


class MakeMoveResponse(BaseModel):
    """Response after player move"""
    game_id: str
    player_move: str
    computer_move: Optional[str] = None
    current_fen: str
    game_over: bool
    result: Optional[GameResult] = None
    move_evaluation: Optional[Dict] = None


class PlayedGameResponse(BaseModel):
    """Complete played game with analysis"""
    game_id: str
    user_id: str
    difficulty: DifficultyLevel
    time_control: TimeControl
    player_color: str
    
    pgn: str
    result: GameResult
    created_at: datetime
    finished_at: Optional[datetime] = None
    
    # Analysis
    analysis_status: AnalysisStatus
    player_accuracy: Optional[float] = None
    computer_accuracy: Optional[float] = None
    
    blunders: int
    mistakes: int
    inaccuracies: int
    best_moves: int
    
    game_summary: Optional[str] = None
    improvement_tips: Optional[str] = None
    
    annotations: List[AnalysisItem] = []

    class Config:
        from_attributes = True


class UserStatsResponse(BaseModel):
    """User statistics for a difficulty level"""
    user_id: str
    difficulty: DifficultyLevel
    
    games_played: int
    wins: int
    losses: int
    draws: int
    win_rate: float
    
    average_accuracy: float
    total_blunders: int
    total_mistakes: int
    best_accuracy: float
    
    # NEW PERFORMANCE FIELDS
    internal_elo_rating: float
    chess_com_username: Optional[str] = None
    recommended_difficulty: DifficultyLevel
    
    total_time_played: int
    last_played: Optional[datetime] = None


class PerformanceHistoryResponse(BaseModel):
    id: int
    user_id: str
    game_id: str
    recorded_at: datetime
    elo_rating: float
    accuracy: float
    difficulty: DifficultyLevel
    
    class Config:
        from_attributes = True


class AllStatsResponse(BaseModel):
    """All user statistics across all difficulties"""
    user_id: str
    total_games: int
    total_wins: int
    total_losses: int
    total_draws: int
    overall_win_rate: float
    
    stats_by_difficulty: List[Dict]
    recent_games: List[Dict] = []
    performance_history: List[PerformanceHistoryResponse] = []


class PersonalizedPuzzleResponse(BaseModel):
    id: int
    user_id: str
    game_id: str
    fen: str
    player_move: str
    best_move: str
    eval_loss: float
    game_phase: Optional[GamePhase]
    motif_type: Optional[str]
    is_solved: bool
    created_at: datetime
    
    class Config:
        from_attributes = True


class PuzzleSolveRequest(BaseModel):
    move: str  # UCI format