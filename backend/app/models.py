from sqlalchemy import Column, String, Integer, Text, Float, DateTime, ForeignKey, Enum, Boolean
from sqlalchemy.orm import relationship
from datetime import datetime
import uuid
import enum
from .database import Base


class AnalysisStatus(str, enum.Enum):
    none = "none"
    queued = "queued"
    running = "running"
    done = "done"
    failed = "failed"


class MistakeType(str, enum.Enum):
    none = "none"
    inaccuracy = "inaccuracy"
    mistake = "mistake"
    blunder = "blunder"
    # Advanced mistake types
    book_deviation = "book_deviation"
    missed_tactic = "missed_tactic"
    strategic_error = "strategic_error"
    time_trouble = "time_trouble"


class MoveQuality(str, enum.Enum):
    """Move quality rating like Lichess"""
    best = "best"
    excellent = "excellent"
    good = "good"
    inaccuracy = "inaccuracy"
    mistake = "mistake"
    blunder = "blunder"


class GamePhase(str, enum.Enum):
    """Game phase classification"""
    opening = "opening"
    middlegame = "middlegame"
    endgame = "endgame"


class PositionType(str, enum.Enum):
    """Position classification"""
    opening = "opening"
    tactical = "tactical"
    positional = "positional"
    positional_complex = "positional_complex"
    positional_simple = "positional_simple"
    endgame = "endgame"


# ===== NEW: Gameplay Enums =====

class DifficultyLevel(str, enum.Enum):
    """ELO-based difficulty levels for playing against computer"""
    beginner = "beginner"      # 800 ELO
    intermediate = "intermediate"  # 1200 ELO
    advanced = "advanced"      # 1600 ELO
    expert = "expert"          # 2000 ELO
    master = "master"          # 2400 ELO


class TimeControl(str, enum.Enum):
    """Time control options"""
    bullet = "bullet"          # 1+0
    blitz = "blitz"            # 5+0
    rapid = "rapid"            # 10+0
    classical = "classical"    # 30+0
    unlimited = "unlimited"    # No time limit


class GameResult(str, enum.Enum):
    """Game outcome"""
    white_win = "white_win"
    black_win = "black_win"
    draw = "draw"
    ongoing = "ongoing"
    abandoned = "abandoned"


# ===== Uploaded Games (Original Functionality) =====

class Game(Base):
    """Uploaded games for analysis"""
    __tablename__ = "games"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, default="default_user")
    pgn = Column(Text, nullable=False)
    initial_fen = Column(String, default="startpos")
    time_control = Column(String, nullable=True)
    result = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    analysis_status = Column(Enum(AnalysisStatus), default=AnalysisStatus.none)
    
    # Overall game analysis
    white_accuracy = Column(Float, nullable=True)
    black_accuracy = Column(Float, nullable=True)
    game_summary = Column(Text, nullable=True)
    
    # Pattern detection
    tilt_detected = Column(Integer, default=0)  # Boolean: series of mistakes
    
    analyses = relationship("Analysis", back_populates="game", cascade="all, delete-orphan")


class Analysis(Base):
    """Move-by-move analysis for uploaded games"""
    __tablename__ = "analyses"

    id = Column(Integer, primary_key=True, autoincrement=True)
    game_id = Column(String, ForeignKey("games.id"), nullable=False)
    move_no = Column(Integer, nullable=False)
    fen = Column(String, nullable=False)
    player_move = Column(String, nullable=False)
    best_move = Column(String, nullable=True)
    eval_before = Column(Float, nullable=True)
    eval_after = Column(Float, nullable=True)
    
    # Enhanced fields
    mistake_type = Column(Enum(MistakeType), default=MistakeType.none)
    move_quality = Column(Enum(MoveQuality), default=MoveQuality.good)
    accuracy = Column(Float, nullable=True)
    eval_loss = Column(Float, nullable=True)
    game_phase = Column(Enum(GamePhase), nullable=True)
    
    # Advanced analysis fields
    position_type = Column(Enum(PositionType), nullable=True)
    complexity_score = Column(Integer, nullable=True)  # 0-10
    analysis_depth = Column(Integer, nullable=True)  # Actual depth used
    is_book_move = Column(Integer, default=0)  # Boolean
    
    # Enhanced analysis
    comment = Column(Text, nullable=True)
    is_critical_moment = Column(Integer, default=0)
    top_moves = Column(Text, nullable=True)  # JSON of top 3 moves
    master_moves = Column(Text, nullable=True)  # JSON of master moves from Lichess
    
    game = relationship("Game", back_populates="analyses")


# ===== NEW: Played Games Against Computer =====

class PlayedGame(Base):
    """Games played against the computer"""
    __tablename__ = "played_games"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, nullable=False, default="default_user")
    
    # Game setup
    difficulty = Column(Enum(DifficultyLevel), nullable=False)
    time_control = Column(Enum(TimeControl), nullable=False)
    player_color = Column(String, nullable=False)  # 'white' or 'black'
    
    # Game state
    pgn = Column(Text, nullable=False)
    current_fen = Column(String, default="startpos")
    result = Column(Enum(GameResult), default=GameResult.ongoing)
    
    # Timing
    created_at = Column(DateTime, default=datetime.utcnow)
    finished_at = Column(DateTime, nullable=True)
    time_spent = Column(Integer, nullable=True)  # Total seconds
    
    # Analysis results
    analysis_status = Column(Enum(AnalysisStatus), default=AnalysisStatus.none)
    player_accuracy = Column(Float, nullable=True)  # User's accuracy %
    computer_accuracy = Column(Float, nullable=True)  # Computer's accuracy %
    
    # Performance metrics
    blunders = Column(Integer, default=0)
    mistakes = Column(Integer, default=0)
    inaccuracies = Column(Integer, default=0)
    best_moves = Column(Integer, default=0)
    
    # AI coaching
    game_summary = Column(Text, nullable=True)  # AI-generated summary
    key_mistakes = Column(Text, nullable=True)  # JSON of critical errors
    improvement_tips = Column(Text, nullable=True)  # AI suggestions
    
    # Relationships
    analyses = relationship("PlayedGameAnalysis", back_populates="game", cascade="all, delete-orphan")


class PlayedGameAnalysis(Base):
    """Move-by-move analysis for played games"""
    __tablename__ = "played_game_analyses"

    id = Column(Integer, primary_key=True, autoincrement=True)
    game_id = Column(String, ForeignKey("played_games.id"), nullable=False)
    move_no = Column(Integer, nullable=False)
    fen = Column(String, nullable=False)
    player_move = Column(String, nullable=False)
    best_move = Column(String, nullable=True)
    eval_before = Column(Float, nullable=True)
    eval_after = Column(Float, nullable=True)
    
    # Enhanced fields
    mistake_type = Column(Enum(MistakeType), default=MistakeType.none)
    move_quality = Column(Enum(MoveQuality), default=MoveQuality.good)
    accuracy = Column(Float, nullable=True)
    eval_loss = Column(Float, nullable=True)
    game_phase = Column(Enum(GamePhase), nullable=True)
    
    # Advanced analysis
    position_type = Column(Enum(PositionType), nullable=True)
    complexity_score = Column(Integer, nullable=True)
    analysis_depth = Column(Integer, nullable=True)
    is_book_move = Column(Integer, default=0)
    
    comment = Column(Text, nullable=True)
    is_critical_moment = Column(Integer, default=0)
    top_moves = Column(Text, nullable=True)
    master_moves = Column(Text, nullable=True)
    
    game = relationship("PlayedGame", back_populates="analyses")


class UserStats(Base):
    """User statistics per difficulty level"""
    __tablename__ = "user_stats"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String, nullable=False)
    difficulty = Column(Enum(DifficultyLevel), nullable=False)
    
    # Game statistics
    games_played = Column(Integer, default=0)
    wins = Column(Integer, default=0)
    losses = Column(Integer, default=0)
    draws = Column(Integer, default=0)
    
    # Performance metrics
    average_accuracy = Column(Float, default=0.0)
    total_blunders = Column(Integer, default=0)
    total_mistakes = Column(Integer, default=0)
    best_accuracy = Column(Float, default=0.0)
    
    # Time tracking
    total_time_played = Column(Integer, default=0)  # Total seconds
    last_played = Column(DateTime, nullable=True)
    
    # NEW PERFORMANCE FIELDS
    internal_elo_rating = Column(Float, default=1200.0)
    chess_com_username = Column(String, nullable=True)
    recommended_difficulty = Column(Enum(DifficultyLevel), default=DifficultyLevel.beginner)
    
    __table_args__ = (
        {'sqlite_autoincrement': True},
    )


class PersonalizedPuzzle(Base):
    """Puzzles generated from user's blunders"""
    __tablename__ = "personalized_puzzles"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String, nullable=False)
    game_id = Column(String, nullable=False)  # Original game ID
    
    fen = Column(String, nullable=False)
    player_move = Column(String, nullable=False)  # The blunder that was played
    best_move = Column(String, nullable=False)    # The solution
    
    eval_loss = Column(Float, nullable=False)
    game_phase = Column(Enum(GamePhase), nullable=True)
    motif_type = Column(String, nullable=True)   # e.g., 'back_rank', 'fork'
    
    is_solved = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    last_attempted = Column(DateTime, nullable=True)
    attempts_count = Column(Integer, default=0)


class PerformanceHistory(Base):
    """Historical records for progress tracking charts"""
    __tablename__ = "performance_history"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String, nullable=False)
    game_id = Column(String, nullable=False)
    recorded_at = Column(DateTime, default=datetime.utcnow)
    
    elo_rating = Column(Float, nullable=False)
    accuracy = Column(Float, nullable=False)
    difficulty = Column(Enum(DifficultyLevel), nullable=False)