# Chess Wizard - Codebase Documentation

## Project Overview
Chess Wizard is an AI-powered chess analysis application with a Flutter frontend and FastAPI backend. It analyzes chess games using Stockfish, provides AI coaching via Ollama LLM, and uses Redis for async job processing.

---

## Backend Architecture (`backend/`)

### Core Files

#### `app/models.py`
- **Purpose**: Defines SQLAlchemy ORM models for database persistence
- **Enums**:
  - `AnalysisStatus`: NONE (not analyzed), QUEUED (waiting for job), RUNNING (job in progress), DONE (complete), FAILED (error)
  - `MistakeType`: NONE (no error), INACCURACY (minor eval loss <50cp), MISTAKE (medium loss, configurable threshold ~100cp), BLUNDER (major loss, configurable threshold ~200cp)
- **Game Model**:
  - Primary key: UUID string
  - Fields: pgn (full game text), initial_fen, time_control, created_at, user_id
  - Relationships: One-to-many with Analysis (cascade delete)
  - Tracks analysis_status to show progress in UI
- **PlayedGame Model**:
  - **Purpose**: Stores games played live against the computer
  - Fields: id (UUID), user_id, difficulty, time_control, player_color, pgn, current_fen, result, finished_at
  - accuracy fields: player_accuracy, computer_accuracy
- **UserStats Model**:
  - **Purpose**: Tracks global user performance across difficulty levels
  - Fields: user_id, difficulty, games_played, wins, losses, draws, last_played
  - Advanced stats: average_accuracy, best_accuracy, total_blunders, total_mistakes
- **Analysis Model**:
  - Primary key: Auto-increment integer
  - Fields: move_no (move number), fen (board state after move), player_move (UCI notation), best_move (what should have been played)
  - Evaluation fields: eval_before (position score before move), eval_after (position score after move)
  - Stores mistake_type and comment for each move
  - Foreign key to Game enables move-by-move retrieval
- **PlayedGameAnalysis Model**:
  - **Purpose**: Analysis specifically for games played against computer
  - Parallel structure to `Analysis` model, linked to `PlayedGame`

#### `app/schemas.py`
- **Purpose**: Pydantic v2 models for request/response validation and serialization
- **Upload Schemas**:
  - `GameUpload`: Input from frontend (pgn string, optional initial_fen, time_control)
  - `GameUploadResponse`: Returns game_id and status after upload
- **Analysis Schemas**:
  - `AnalysisItem`: Single move data (move_no, player_move, best_move, eval_before, eval_after, mistake_type, comment, fen)
  - `AnalysisSummary`: Aggregate stats (acpl - average centipawn loss, blunder/mistake/inaccuracy counts)
  - `GameResponse`: Complete game response combining Game model + analyses list
  - `AnalysisStatusResponse`: Current status and progress for polling
- **Job Schemas**:
  - `JobStatusResponse`: RQ job status (queued/started/finished/failed) with result or error
- **LLM Schemas**:
  - `ChatRequest`: Message text + optional game_id and move_number for context
  - `ChatResponse`: LLM reply and optional context field
  - `MistakeExplanationRequest`: Game_id + move_number to explain specific error
  - `GameSummaryRequest`: Game_id to get overall game analysis
- **Gameplay Schemas**:
  - `GameCreate`: Request to start a new game vs computer
  - `MoveRequest`: Request to push a move in a live game
  - `MoveResponse`: Computer's response (move, FEN, game over status)
  - `FinishGameRequest`: Request to manually end a game (timeout/resignation)
  - `UserStatsResponse`: Full stats for a user

#### `app/database.py`
- **Purpose**: SQLAlchemy database setup and session management
- **Configuration**:
  - `DATABASE_URL`: Retrieved from environment (defaults to SQLite)
  - Handles SQLite-specific connection args (check_same_thread)
- **SessionLocal**: Sessionmaker bound to engine for creating DB sessions
- **Base**: Declarative base for all ORM models
- **Functions**:
  - `get_db()`: FastAPI dependency that yields DB session, ensures proper cleanup with try/finally
  - `init_db()`: Calls Base.metadata.create_all() to create tables on startup if they don't exist

#### `app/main.py`
- **Purpose**: FastAPI application entry point and all HTTP endpoints
- **Startup Events**:
  - `startup_event()`: Initializes DB, checks Redis and Ollama health, logs status
- **Endpoints**:
  - `GET /`: Health check returning API version and feature list
  - `POST /games/upload`: Creates game record in DB, returns game_id
  - `POST /games/{game_id}/analyze`: Main analysis trigger - tries async via Redis queue first, falls back to sync if Redis unavailable
  - `GET /games/{game_id}`: Returns game with all analysis results formatted via GameResponse schema
  - `GET /analysis/{game_id}/status`: Returns current status for polling (used by frontend)
  - `GET /jobs/{job_id}/status`: Returns RQ job status for advanced tracking
  - **Gameplay Endpoints**:
    - `POST /play/create`: Start a new game against Stockfish
    - `POST /play/move`: Send player move, get computer response + evaluation
    - `POST /play/finish`: Manually end a game (resignation/timeout)
    - `GET /stats/{user_id}`: Get global user statistics
    - `GET /stats/{user_id}/{difficulty}`: Get stats for specific level
  - `POST /chat`: Accepts ChatRequest, sends to LLMService, returns ChatResponse from Ollama
    - New: Supports `PlayedGame` context for live coaching.
  - `POST /explain/mistake`: Gets specific move analysis via LLMService.build_mistake_explanation_prompt()
  - `POST /explain/game`: Gets overall game summary via LLMService.build_game_summary_prompt()
  - `GET /health`: Extended health check with Ollama status
- **CORS**: Configured to accept all origins (should be restricted in production)
- **Error Handling**: Returns 404 for missing games, 400 for invalid uploads, 503 if Ollama offline

### Service Layer

#### `app/services/engine_service.py`
- **Purpose**: Stockfish chess engine integration for game analysis
- **Configuration**:
  - `STOCKFISH_PATH`: Path to stockfish executable (env var, defaults to homebrew path)
  - `ANALYSIS_DEPTH`: How many moves deep to analyze (configurable, default 20)
  - `BLUNDER_THRESHOLD`: Eval drop in centipawns to classify as blunder (default 200cp)
  - `MISTAKE_THRESHOLD`: Eval drop to classify as mistake (default 100cp)
  - Inaccuracy threshold: 50cp
- **Key Methods**:
  - `parse_pgn()`: Parses PGN string using python-chess library with fallback manual parser for malformed PGNs
  - `_parse_pgn_fallback()`: Extracts moves using regex when standard parsing fails, reconstructs game
  - `evaluate_position()`: Launches Stockfish engine, gets centipawn score and principal variation (best move)
  - `classify_mistake()`: Compares eval before/after move, returns mistake type string
  - `analyze_game()`: Main method - for each move in game: evaluate before, make move, evaluate after, classify, generate comment
  - `generate_comment()`: Creates readable explanation of why move was good/bad
  - `calculate_summary()`: Aggregates stats across all moves (ACPL, mistake counts)
- **Error Handling**: Logs warnings for unparseable moves, continues analysis rather than failing
- **Engine Management**: Uses SimpleEngine context manager, ensures proper cleanup

#### `app/services/game_service.py`
- **Purpose**: Business logic for game management and response formatting
- **Initialization**: Creates EngineService instance for summary calculations
- **Key Methods**:
  - `create_game()`: Instantiates Game model with uploaded PGN, saves to DB, returns new game object
  - `get_game()`: Simple DB query by game_id, returns Game ORM object or None
  - `update_analysis_status()`: Updates game.analysis_status and commits to DB (used for QUEUED → RUNNING → DONE transitions)
  - `get_game_response()`: Converts ORM Game object to API response schema:
    - Fetches all Analysis records for game
    - Calls engine_service.calculate_summary() if analyses exist
    - Converts Analysis ORM objects to AnalysisItem schemas
    - Returns GameResponse with all data properly formatted
- **Response Format**: Ensures frontend receives properly typed and structured data matching schema contracts

#### `app/services/llm_service.py`
- **Purpose**: Integration with Ollama for AI chess coaching
- **Configuration**:
  - `OLLAMA_BASE_URL`: Ollama server endpoint (env var, defaults to localhost:11434)
  - `OLLAMA_MODEL`: Model to use (default llama3.1:8b)
  - `OLLAMA_TIMEOUT`: Request timeout in seconds (default 60s)
- **Key Methods**:
  - `check_ollama_health()`: Async call to /api/tags endpoint, returns bool for health status
  - `generate_response()`: Core method - sends prompt to Ollama via /api/generate endpoint, returns text response
    - Supports system prompts for role-playing as chess coach
    - Uses aiohttp for async HTTP calls
    - Error handling for connection issues and timeouts
    - Returns fallback error message if Ollama unreachable
  - `build_mistake_explanation_prompt()`: Constructs detailed prompt for explaining a specific move error:
    - Includes move number, player move, best move, eval drop
    - Requests exactly 3 sentences of analysis
    - Emphasizes concrete explanations (pieces, squares, threats)
  - `build_game_summary_prompt()`: Creates prompt for overall game analysis
  - Singleton instance `llm_service` created for global use
- **Async Pattern**: All methods use async/await for non-blocking I/O

#### `app/services/game_play_service.py`
- **Purpose**: Real-time chess gameplay logic against Stockfish
- **Difficulty Management**:
  - Maps difficulty levels (Beginner to Master) to Stockfish skill levels and ELO.
  - Uncaps "Master" level for maximum engine strength (~2800 ELO).
- **Key Methods**:
  - `create_game()`: Initializes a new Board, handles computer's first move if player is Black.
  - `make_move()`: 
    - Validates player move (supports UCI and SAN).
    - **Auto-Promotion**: Automatically promotes pawns to Queen if target rank reached without suffix.
    - Generates Stockfish response using `_make_computer_move`.
    - Detects game-over states (checkmate, stalemate, etc.).
  - `finish_game()`: Handles manual termination and result sync.
  - `_update_user_stats()`: Updates counters in `UserStats` model upon game completion.
- **Engine Configuration**: Dynamically configures `UCI_LimitStrength` and `UCI_Elo` based on chosen level.

### Infrastructure

#### `app/core/redis_config.py`
- **Purpose**: Redis connection management and RQ job queue setup
- **RedisManager Class**:
  - Singleton pattern for single connection instance
  - Configuration from environment: REDIS_HOST (default localhost), REDIS_PORT (6379), REDIS_DB (0)
  - Lazy initialization - connects only when first accessed
  - `connection` property: Redis client with decode_responses=True for string handling
  - `queue` property: RQ Queue instance for enqueueing background jobs
  - `is_healthy()`: Tests connection with ping(), used in startup checks
- **Global Instance**: `redis_manager` singleton available for import throughout backend
- **Job Queue**:
  - Default timeout: 600 seconds (10 minutes for long analyses)
  - Result TTL: 3600 seconds (results kept 1 hour after completion)
  - Used by main.py to enqueue analyze_game_task
- **Error Handling**: Gracefully handles connection failures, startup logs warnings if Redis unavailable

#### `app/workers/tasks.py`
- **Purpose**: Background task definitions executed by RQ workers (separate process)
- **Setup**:
  - Imports models and services from main app
  - Creates separate SQLAlchemy engine/session for worker process (worker has different DB connection context)
  - Path manipulation to import parent modules
- **Functions**:
  - `get_worker_db()`: Returns SessionLocal session for worker (DB connection pool access)
  - `analyze_game_task(game_id)`: Main worker function for async analysis:
    1. Fetches Game record from DB
    2. Updates status to RUNNING
    3. Initializes EngineService (loads Stockfish)
    4. Calls engine_service.analyze_game() to get move-by-move analysis
    5. Deletes any old Analysis records for this game
    6. Saves new Analysis records to DB
    7. Updates Game status to DONE
    8. Returns success dict with move count
    9. On error: Updates status to FAILED, logs full exception, returns error dict
- **Error Handling**: Try/finally ensures DB connection cleanup even if analysis fails
- **Logging**: Comprehensive logging for debugging worker execution
- **Design**: Runs independently from FastAPI process, can be scaled horizontally with multiple workers

### Configuration Files

#### `requirements.txt`
- **Purpose**: Python package dependencies for backend
- **Core Framework**: fastapi==0.109.0, uvicorn[standard]==0.27.0
- **Database**: sqlalchemy==2.0.25 (ORM), pydantic==2.5.3 (validation)
- **Chess**: python-chess==1.999 (PGN parsing, board logic)
- **Async/Jobs**: redis==5.0.1 (connection), rq==1.16.0 (job queue), aiohttp==3.9.1 (async HTTP)
- **Utilities**: python-multipart==0.0.6 (form parsing), pydantic-settings==2.1.0 (env config)
- All versions pinned for reproducible deployments

#### `Dockerfile`
- **Purpose**: Container image for backend service
- **Base**: python:3.11-slim (small Python runtime)
- **Dependencies**:
  - Installs stockfish package via apt-get (provides /usr/games/stockfish binary)
  - Cleans apt cache to reduce image size
- **Setup**:
  - Workdir /app for application code
  - Copies requirements.txt and installs via pip (--no-cache-dir for smaller image)
  - Copies app/ directory
- **Environment**:
  - Sets env vars for Stockfish path, database, analysis depth, thresholds
  - Ready for Docker Compose or Kubernetes deployment
- **Entrypoint**: Runs uvicorn server on 0.0.0.0:8000 (accessible from outside container)

#### `Dockercompose.yml`
- **Purpose**: Orchestrate three containers for full application stack
- **Services**:
  1. **redis** (base image: redis:7-alpine):
     - Persistent data volume (redis_data)
     - Port 6379 exposed
     - Health check with redis-cli ping
     - Enables job queue for async analysis
  
  2. **backend** (built from Dockerfile):
     - Port 8000 exposed for API
     - Environment: Stockfish path, database URL, analysis settings
     - Depends on redis service with health check
     - Volumes for live code updates during development
     - Extra hosts: allows connecting to host.docker.internal (Ollama on host machine)
  
  3. **worker** (built from Dockerfile):
     - Command: rq worker (starts RQ worker listening to Redis queue)
     - Same environment and volumes as backend
     - Consumes analyze_game_task jobs from Redis
     - Can be scaled with multiple container replicas
  
  4. **Volumes**:
     - redis_data: Redis persistent storage
     - chess_data: Shared data between containers
- **Network**: All containers communicate via Docker network by service name

---

## Backend Deep Dive

### Architecture Patterns

#### Request/Response Cycle
```
Client (Flutter) → FastAPI Endpoint → Service Layer → Database/External Service → Response Schema → Client
```

#### Async Job Processing
```
POST /games/{id}/analyze
  ↓
Check Redis health
  ↓
If Redis healthy:
  - Update game status to QUEUED
  - Enqueue analyze_game_task to RQ
  - Return job_id immediately
  - Client polls /analysis/{game_id}/status
Else:
  - Run analysis synchronously
  - Block until complete
  - Return results
```

### Database Schema

**Games Table**:
- id (UUID): Primary key
- pgn (TEXT): Full game notation
- user_id (STRING): User identifier
- analysis_status (ENUM): Current job status
- created_at (DATETIME): Upload timestamp
- initial_fen, time_control: Metadata
- white_accuracy (FLOAT): NEW - White's overall accuracy %
- black_accuracy (FLOAT): NEW - Black's overall accuracy %
- game_summary (TEXT): NEW - AI-generated game summary

**Analyses Table**:
- id (INT): Primary key
- game_id (FK): Links to Games table
- move_no (INT): Move number (1, 2, 3...)
- fen (STRING): Board position after move
- player_move (STRING): Move in UCI format (e2e4)
- best_move (STRING): What should have been played
- eval_before, eval_after (FLOAT): Centipawn scores
- mistake_type (ENUM): Original classification (none/inaccuracy/mistake/blunder)
- move_quality (ENUM): NEW - Detailed quality rating (best/excellent/good/inaccuracy/mistake/blunder)
- accuracy (FLOAT): NEW - Move accuracy percentage (0-100%)
- eval_loss (FLOAT): NEW - Centipawns lost on this move
- game_phase (ENUM): NEW - Phase classification (opening/middlegame/endgame)
- comment (TEXT): Human explanation
- is_critical_moment (INT): NEW - Boolean flag (1/0) for turning point moves
- top_moves (TEXT): NEW - JSON of top 3 alternative moves

**Enums**:
- AnalysisStatus: none, queued, running, done, failed
- MistakeType: none, inaccuracy, mistake, blunder
- MoveQuality: NEW - best, excellent, good, inaccuracy, mistake, blunder
- GamePhase: NEW - opening, middlegame, endgame

**Relationships**: Game → many Analyses (cascade delete)

### Analysis Flow in Detail

1. **PGN Parsing**:
   - python-chess parses PGN notation
   - Fallback regex parser for malformed PGNs
   - Validates board state

2. **Position Evaluation**:
   - Stockfish evaluates position at search depth N
   - Returns score (positive = white advantage, negative = black advantage)
   - Also returns principal variation (best move sequence)

3. **Move Classification**:
   - eval_before: Position evaluation before player's move
   - eval_after: Position evaluation after player's move (negated for perspective)
   - eval_drop: abs(eval_after - eval_before)
   - If eval_drop ≥ 200: BLUNDER
   - Else if eval_drop ≥ 100: MISTAKE
   - Else if eval_drop ≥ 50: INACCURACY
   - Else: NONE (good move)

4. **Comment Generation**:
   - Explains what went wrong tactically/strategically
   - References pieces, squares, threats
   - Based on position before/after

5. **Summary Statistics**:
   - ACPL (Average Centipawn Loss): Average eval drop per move
   - Blunder count: Number of position-losing moves
   - Mistake count: Medium errors
   - Inaccuracy count: Minor errors

### Error Handling Strategy

- **PGN Parsing Errors**: Continue to next move, log warning
- **Stockfish Errors**: Log error, skip move, mark with None values
- **Job Failures**: Update game status to FAILED, store error message
- **Ollama Offline**: Return 503 status, suggest starting Ollama
- **Database Errors**: Rollback transaction, return 400 bad request

### Performance Considerations

- **Analysis Time**: ~1-5 minutes per game depending on length and depth
- **Database**: SQLite suitable for development, use PostgreSQL for production
- **Stockfish Depth**: Configurable (depth 20 = good balance between accuracy and speed)
- **Worker Scaling**: Multiple RQ workers can process jobs in parallel
- **Caching**: Analysis results cached in database, no recomputation
- **Async**: Long-running analyses don't block other API requests

### Configuration Management

Backend configuration via environment variables:

```bash
STOCKFISH_PATH=/path/to/stockfish
ANALYSIS_DEPTH=20
BLUNDER_THRESHOLD=200
MISTAKE_THRESHOLD=100
DATABASE_URL=sqlite:///./chess_coach.db
REDIS_HOST=localhost
REDIS_PORT=6379
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=llama3.1:8b
OLLAMA_TIMEOUT=60
```

### Logging

- All services log to stdout/stderr (captured by Docker)
- Log levels: INFO (normal operation), WARNING (recoverable issues), ERROR (failures)
- Startup logs show service health (Redis, Ollama, Database)
- Worker logs show job start/end and any errors

---

## Frontend Architecture (`frontend/chess_coach_app/`)

### Configuration Files

#### `pubspec.yaml`
- **Purpose**: Flutter project dependencies and metadata
- **Package Info**:
  - name: chess_coach_app
  - version: 1.0.0+1
  - SDK constraint: >=3.0.0 <4.0.0 (Dart 3.0+)
- **Dependencies**:
  - `flutter`: Core Flutter SDK
  - `http: ^1.1.0`: HTTP client for REST API calls (null-safe)
  - `flutter_chess_board: ^1.0.1`: Interactive chess board UI widget
  - `intl: ^0.19.0`: Internationalization for date/number formatting
- **Dev Dependencies**:
  - `flutter_test`: Testing framework
  - `flutter_lints: ^3.0.0`: Code style and lint rules
- **Flutter Config**:
  - `uses-material-design: true`: Enables Material 3 design
  - Material 3 design system for modern UI/UX

#### `lib/main.dart`
- **Purpose**: Flutter application entry point and root widget
- **Contains**:
  - `main()`: Entry function that calls runApp()
  - `ChessCoachApp`: Root StatelessWidget
- **Theme Configuration**:
  - Material 3 color scheme seeded from Colors.blue
  - `useMaterial3: true` enables modern Material Design
  - ColorScheme automatically generates light/dark variants
- **Navigation**:
  - `home: HomeScreen()` sets default route
  - `debugShowCheckedModeBanner: false` removes debug banner in corner

### Models

#### `lib/models/game.dart`
- **Purpose**: Data models for representing chess games and analysis summaries
- **Game Class**:
  - Primary Fields: id, pgn (full game notation), analysisStatus (string), createdAt (DateTime)
  - Enhanced Fields:
    - `whiteAccuracy`: White player's overall accuracy percentage (0-100%)
    - `blackAccuracy`: Black player's overall accuracy percentage (0-100%)
    - `gameSummary`: AI-generated textual summary of the entire game
  - Relationships: Optional AnalysisSummary, list of AnalysisItem annotations
  - `fromJson()`: Deserializes API response with null-safe handling
  
- **AnalysisSummary Class**:
  - Overall Statistics:
    - `acpl`: Average centipawn loss (inherited from old design)
    - `whiteAccuracy`, `blackAccuracy`: Percentage accuracy for each side
  - Move Quality Counts:
    - `blunders`, `mistakes`, `inaccuracies` (original fields)
    - `goodMoves`, `excellentMoves`, `bestMoves` (NEW)
  - Phase Breakdown:
    - `openingAccuracy`, `middlegameAccuracy`, `endgameAccuracy`: Per-phase accuracy
  - Critical Analysis:
    - `criticalMoments`: List of move numbers where game turned
    - `strengths`, `weaknesses`: AI-identified player patterns
    - `keyMistakeMove`: Move number of most impactful error
  - Helper Methods:
    - `overallAccuracy`: Average of both players' accuracy
    - `totalErrors`: Sum of all error types
    - `qualityMovePercentage`: % of moves that were good or better
  - Used for displaying comprehensive game statistics

#### `lib/models/analysis.dart`
- **Purpose**: Move-level analysis data representation
- **AnalysisItem Class**:
  - Basic Properties: moveNo, playerMove (UCI notation), bestMove, evalBefore, evalAfter, fen
  - Mistake Classification: mistakeType ("blunder"/"mistake"/"inaccuracy"/"none")
  - Enhanced Fields:
    - `moveQuality`: Detailed quality rating ("best", "excellent", "good", "inaccuracy", "mistake", "blunder")
    - `accuracy`: 0-100% accuracy for this specific move
    - `evalLoss`: Centipawns lost on this move
    - `gamePhase`: Move phase ("opening", "middlegame", "endgame")
    - `isCriticalMoment`: Boolean flag for turning point moves
    - `topMoves`: JSON string of top 3 alternative moves
  - `comment`: AI-generated explanation
  - Helper Getters:
    - `isMistake`: Boolean check
    - `mistakeLabel`: UI-friendly label
    - `moveQualityLabel`: Human-readable quality string
    - `gamePhaseLabel`: Formatted phase name
    - `accuracyPercentage`: Formatted accuracy string
  - `fromJson()`: Safe deserialization with null fallbacks

#### `lib/models/chat.dart`
- **Purpose**: Chat and LLM communication models
- **ChatMessage Class**:
  - Properties: role ("user" or "assistant"), content (message text), timestamp (DateTime), context (optional)
  - Constructor: Auto-generates timestamp if not provided
  - `isUser`: Getter to check if message is from user or AI
  - Represents single message in conversation history
- **ChatRequest Class**:
  - Properties: message (text to send), gameId (optional for context), moveNumber (optional specific move)
  - `toJson()`: Converts to JSON for API POST with null-coalescing for optional fields
  - Enables context-aware questions about specific moves
  - `fromJson()`: Deserializes Ollama response from backend
- **PlayedGame Class**:
  - **Purpose**: Represents a game played vs computer
  - Fields: id, difficulty, playerColor, pgn, currentFen, result, playerAccuracy, computerAccuracy
- **UserStats Class**:
  - **Purpose**: Global statistics for the user
  - Fields: gamesPlayed, wins, losses, draws, winRate, bestAccuracy, averageAccuracy

### Services

#### `lib/services/api_service.dart`
- **Purpose**: All HTTP communication with FastAPI backend
- **Configuration**:
  - `baseUrl`: Defaults to http://localhost:8000 (configurable for different environments)
  - Singleton pattern for reuse across screens
- **Upload Methods**:
  - `uploadGame(pgn)`: POST to /games/upload with PGN data
    - Returns game_id for subsequent operations
    - Error handling: Throws exception on non-200 status
- **Analysis Methods**:
  - `analyzeGame(gameId)`: POST to /games/{id}/analyze to trigger analysis
    - No return value, just triggers backend job
  - `getGame(gameId)`: GET /games/{id} to fetch complete game with results
    - Returns Game object with all analyses
  - `getAnalysisStatus(gameId)`: GET /analysis/{id}/status for polling
    - Returns JSON with current status and progress
  - `pollUntilAnalysisComplete(gameId)`: Polls status every 2 seconds with 5-minute timeout
    - Used by upload screen to wait for analysis
    - Throws on timeout or failure status
- **Chat Methods**:
  - `sendChatMessage(request)`: POST to /chat with ChatRequest
    - Sends message + optional game_id and move_number for context
    - Returns ChatResponse from Ollama
    - 503 handling: Checks if Ollama is offline
  - `explainMistake(gameId, moveNumber)`: POST to /explain/mistake
    - Gets detailed AI explanation of specific error
  - `explainGame(gameId)`: POST to /explain/game
    - Gets overall game analysis from AI coach
- **Gameplay Methods**:
  - `createPlayedGame(difficulty, timeControl, playerColor)`: POST /play/create
  - `makeMove(gameId, move)`: POST /play/move
  - `finishGame(gameId, result)`: POST /play/finish (Syncs resignations/timeouts)
  - `getUserStats(user_id)`: GET /stats/{user_id}
- **Health Checks**:
  - `checkHealth()`: GET / to verify backend running
  - Returns status and Ollama availability
  - Used in chat_screen before allowing messages
- **Error Handling**:
  - All methods wrap in try/catch
  - Distinguish network errors vs API errors
  - Provides user-friendly error messages

### Screens

#### `lib/screens/home_screen.dart`
- **Purpose**: Landing screen and app entry point
- **Layout Structure**:
  - `Scaffold`: Basic Material layout with AppBar
  - AppBar: Title "AI Chess Coach" centered, no elevation
  - Body: SingleChildScrollView with centered Column
- **UI Components**:
  - Trophy icon in amber circle (80x80 with 24 padding)
  - Welcome heading: "Welcome to AI Chess Coach"
  - Subtitle: "Analyze your games with Stockfish and get personalized coaching"
  - Main CTA button: "Upload & Analyze PGN" with upload icon
    - Elevated button with custom styling (rounded corners, padding)
    - Navigates to UploadScreen on press
  - Footer: "Free • Open Source • Powered by Stockfish"
- **Navigation**: 
  - `HomeScreen` provides options for "Analysis Mode" and "Play Against AI".
  - Navigates to `UploadScreen` or `DifficultySelectScreen`.

#### `lib/screens/upload_screen.dart`
- **Purpose**: Game upload interface for PGN input
- **StatefulWidget**: Manages isLoading and errorMessage state
- **Features**:
  - PGN text input field (large, multi-line)
  - "Load Sample" button to fill with example game
  - "Upload & Analyze" button that:
    1. Validates PGN not empty
    2. Sets loading state
    3. Calls api_service.uploadGame()
    4. Shows "Analyzing..." dialog
    5. Polls api_service.pollUntilAnalysisComplete()
    6. Navigates to GameAnalysisScreen when done
  - Error display with retry option
- **Sample PGN**: Pre-defined game included for user convenience
- **UI Elements**:
  - Info card with upload instructions
  - PGN input with border styling
  - Action buttons with proper spacing
  - Error messages in red text
  - Loading spinner in dialog

#### `lib/screens/game_analysis_screen.dart`
- **Purpose**: Main analysis viewer with interactive chess board
- **Stateful Widget**: Manages board state, current move index, move list
- **Components**:
  - **Chess Board**: flutter_chess_board widget with ChessBoardController
    - Displays current position
    - Synchronized with move index
  - **Navigation Controls**: 
    - First, Previous, Next, Last buttons
    - Move counter display
  - **Move List**:
    - Scrollable list of all moves
    - Each move shows:
      - Move number and notation
      - Mistake indicator (icon + color)
      - Evaluation scores before/after
    - Current move highlighted
    - Tap to jump to specific move
  - **Analysis Details Panel**:
    - Shows analysis for current move
    - Player move vs best move
    - Eval drop calculation
    - AI-generated comment explaining error
    - Mistake type classification
- **Statistics Display**:
  - ACPL (Average Centipawn Loss)
  - Total blunders, mistakes, inaccuracies
  - Game metadata (date, result, time control)
- **Actions**:
  - Chat button: Opens ChatScreen for AI coaching
  - Export button: (if implemented)
- **Methods**:
  - `_loadGame()`: Fetches game from API
  - `_initializeBoard()`: Sets up chess board
  - `_extractMoves()`: Parses PGN to get move list
  - `_goToMove(index)`: Displays position after move N
  - Navigation helpers: _previousMove(), _nextMove(), etc.
  - `_getMistakeColor()` and `_getMistakeIcon()`: UI styling based on mistake type

#### `lib/screens/chat_screen.dart`
- **Purpose**: AI coaching chat interface
- **Stateful Widget**: Manages message list, user input, loading state
- **Features**:
  - **Message Display**:
    - Scrollable chat history (ListView)
    - User messages on right (blue background)
    - AI responses on left (gray background)
    - Auto-scroll to latest message
  - **Message Input**:
    - TextEditingController for user input
    - Send button that:
      1. Validates message not empty
      2. Adds to message list
      3. Calls api_service.sendChatMessage()
      4. Displays response
  - **Health Checks**:
    - Calls checkHealth() on screen load
    - Disables chat if Ollama offline
    - Shows warning message if unavailable
- **Context Awareness**:
  - Can reference current game (gameId from constructor)
  - Can ask about specific move (moveNumber parameter)
  - Backend uses context to craft more relevant responses
- **Error Handling**:
  - Displays error message if API call fails
  - Suggests starting Ollama if service offline
- **UI Styling**:
  - Messages formatted as bubbles/cards
  - Different styling for user vs assistant
  - Timestamp display (optional)
  - Loading spinner while waiting for response
#### `lib/screens/play_game_screen.dart`
- **Purpose**: Live gameplay against Stockfish
- **Features**:
  - Interactive board with legal move highlights.
  - Game clock display for player and computer.
  - Move history sidebar.
  - "Resign" button (flag icon) and timeout handling.
  - Automatic transition to analysis or stats upon completion.
- **Logic**: Calls `api_service.makeMove` for every player action; handles computer response delay UI.

#### `lib/screens/difficulty_select_screen.dart`
- **Purpose**: Configuration for new games vs computer
- **Allows selecting**:
  - Difficulty Level (Beginner to Master).
  - Time Control (Bullet to Unlimited).
  - Player Side (White/Black).

#### `lib/screens/stats_dashboard_screen.dart`
- **Purpose**: Visualization of user's chess progress
- **Display**:
  - Win/Loss/Draw ratios per difficulty.
  - ACPL and Accuracy charts.
  - Recent history of games played vs computer.

---

## Frontend Deep Dive

### Architecture Patterns

#### State Management
- **Simple StatefulWidget Pattern**: Each screen manages its own state
- **No external state management** (no Provider, BLoC, or Riverpod)
- Suitable for app size and complexity
- Could be refactored to Provider for scalability

#### Navigation Flow
```
HomeScreen
  ↓ (Upload & Analyze button)
  ↓
UploadScreen
  ├─ Enter PGN
  ├─ Upload Game
  ├─ Poll Status
  ↓ (When analysis complete)
  ↓
GameAnalysisScreen
  ├─ Display Board + Moves
  ├─ Navigate Moves
  ├─ View Analysis
  ├─ [Chat Button]
  ↓ (Optional - tap Chat)
  ↓
ChatScreen
  ├─ Check Ollama Health
  ├─ Send Messages
  ├─ Get AI Responses
```

### Data Flow Patterns

#### Upload & Analysis Flow
```
User enters PGN
  ↓
api_service.uploadGame(pgn)
  ↓ HTTP POST
Backend creates Game record
  ↓ returns game_id
api_service.analyzeGame(game_id)
  ↓ HTTP POST
Backend queues job (Redis)
  ↓
Show "Analyzing..." dialog
  ↓
api_service.pollUntilAnalysisComplete(game_id)
  ├─ Loop: GET /analysis/{id}/status every 2 seconds
  ├─ Check if status == "done"
  ├─ Timeout if > 5 minutes
  ↓
api_service.getGame(game_id)
  ↓ HTTP GET
Fetch complete game with all analyses
  ↓
Game.fromJson() deserializes data
  ↓
GameAnalysisScreen receives Game object
  ↓
Display board + move list
```

#### Move Navigation Logic
```
PGN string (e4 e5 Nf3 Nc6...)
  ↓
RegExp extracts moves
  ↓
List<String> _moves = ["e4", "e5", "Nf3", ...]
  ↓
User taps navigation button
  ↓
_goToMove(index) called
  ├─ Reset board to starting position
  ├─ Loop through moves 0 to index
  ├─ Make each move on board
  ├─ Update _currentMoveIndex
  ↓
Board displays position after move N
  ↓
UI shows analysis for move N
```

#### Chat Context Flow
```
User sends message in ChatScreen
  ↓
ChatRequest created with:
  - message text
  - gameId (for position reference)
  - moveNumber (specific move context, optional)
  ↓
api_service.sendChatMessage(request)
  ↓ HTTP POST /chat
Backend receives context
  ↓
LLMService.generate_response() with crafted prompt
  ├─ If moveNumber provided:
  │   └─ Create move-specific question
  └─ If gameId provided:
      └─ Include game history
  ↓
Ollama responds with AI coaching
  ↓
ChatResponse.fromJson() parses reply
  ↓
Display in chat history
```

### Widget Tree Structure

```
ChessCoachApp (MaterialApp)
  └─ HomeScreen (Scaffold)
      ├─ AppBar
      └─ Body
          └─ SingleChildScrollView
              └─ Column
                  ├─ Icon
                  ├─ Text
                  └─ ElevatedButton → UploadScreen

UploadScreen (Scaffold)
  ├─ AppBar
  └─ Body (Padding)
      └─ Column
          ├─ Card
          │   ├─ TextField (PGN input)
          │   └─ Buttons
          ├─ Error message (conditional)
          └─ Sample buttons

GameAnalysisScreen (Scaffold)
  ├─ AppBar
  └─ Body (Column/Row)
      ├─ ChessBoardView (flutter_chess_board)
      ├─ Navigation Buttons
      ├─ Move List (ListView)
      ├─ Analysis Details (Card)
      └─ Chat Button

ChatScreen (Scaffold)
  ├─ AppBar
  └─ Body (Column)
      ├─ Message List (ListView)
      ├─ Status message (if Ollama offline)
      └─ Input Area
          ├─ TextField
          └─ Send Button
```

### HTTP Request Patterns

All API calls use `http` package with try/catch error handling:

```dart
Future<T> method() async {
  try {
    final response = await http.post(
      Uri.parse('$baseUrl/endpoint'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode(data),
    );
    
    if (response.statusCode == 200) {
      final data = jsonDecode(response.body);
      return Model.fromJson(data);
    } else {
      throw Exception('Failed: ${response.statusCode}');
    }
  } catch (e) {
    throw Exception('Error: $e');
  }
}
```

**Error Handling Strategy**:
- Network errors (no connection): "Network error: ..."
- API errors (non-200): "Failed to ...: {status code}"
- Ollama offline (503): Special message suggesting to start Ollama
- Parse errors: "Error parsing response"

### UI/UX Patterns

#### Color Coding for Mistakes
```
Green:     No mistake (good move)
Yellow:    Inaccuracy (minor eval loss)
Orange:    Mistake (medium eval loss)
Red:       Blunder (major eval loss)
```

#### Responsive Design
- Single-column layout adapts to screen size
- ScrollView prevents overflow on small screens
- Card-based design breaks UI into logical sections
- Padding/margin consistent throughout

#### Loading States
- Circular progress indicator in dialogs
- "Analyzing..." text while polling
- Loading state on buttons (disabled during request)
- Error messages replace loading on failure

### Performance Optimizations

1. **Lazy Loading**: Only fetch game when entering GameAnalysisScreen
2. **Polling Efficiency**: 2-second interval balances responsiveness and server load
3. **Move Parsing**: Regex extract once, reuse throughout session
4. **Board State**: ChessBoardController manages efficient updates
5. **Image Optimization**: Chess pieces are part of flutter_chess_board package (no extra assets)

### Development Patterns

#### Key Flutter Concepts Used
- **StatelessWidget**: HomeScreen (pure presentation)
- **StatefulWidget**: UploadScreen, GameAnalysisScreen, ChatScreen (state management)
- **Scaffold**: Standard Material layout (AppBar, Body, FloatingButton)
- **SingleChildScrollView**: Handles overflow on small screens
- **ListView**: Efficient rendering of long move lists
- **Cards**: Material design containers with elevation
- **TextEditingController**: Manual input management
- **Future/async-await**: Async HTTP operations
- **Null-coalescing** (`?.`, `??`): Safe optional handling
- **Material 3**: Modern design with ColorScheme

### Configuration

**API Configuration**:
```dart
const String baseUrl = 'http://localhost:8000';
```
- Hardcoded for development
- Should use environment variables or config file for production
- Can be changed in ApiService constructor

**Polling Configuration**:
```dart
Duration pollInterval = const Duration(seconds: 2);
Duration timeout = const Duration(minutes: 5);
```
- Poll every 2 seconds (responsive but not overwhelming)
- Timeout after 5 minutes (reasonable for chess analysis)

### Known Limitations & Future Improvements

1. **No Offline Support**: Requires backend connection
2. **No Caching**: Repeated API calls not cached
3. **No Local Storage**: Game history not persisted locally
4. **Limited Platform Support**: Optimized for mobile, web compatibility varies
5. **Single User**: No user accounts or multiplayer
6. **Manual URL**: API URL hardcoded (could use QR code for setup)

---

### Upload & Analysis Flow
1. User pastes PGN in `UploadScreen`
2. `api_service.uploadGame()` → Backend creates `Game` record
3. `api_service.analyzeGame()` → Backend queues job or runs sync analysis
4. Job: `analyze_game_task()` runs Stockfish on each move, stores `Analysis` records
5. Frontend polls `getAnalysisStatus()` until `status == "done"`
6. Navigates to `GameAnalysisScreen` showing results

### Analysis Process (Backend)
1. `EngineService.analyze_game()` parses PGN
2. For each move: evaluate position before/after
3. Compare with best move from Stockfish
4. Classify mistake type based on evaluation drop
5. Store in DB as `Analysis` records with FEN, evaluation, mistake type

### Chat Flow
1. User types message in `ChatScreen`
2. `api_service.sendChatMessage()` sends to backend
3. Backend's LLM endpoint uses `LLMService` to call Ollama
4. Ollama returns AI response
5. Display in chat history

---

## Key Technologies

| Component | Technology | Purpose |
|-----------|-----------|---------|
| Backend Server | FastAPI | API endpoints, request routing |
| Database | SQLite/SQLAlchemy | Persistent game and analysis storage |
| Chess Engine | Stockfish | Position evaluation and analysis |
| Async Jobs | Redis + RQ | Background analysis processing |
| LLM | Ollama (llama3.1:8b) | AI coaching and explanations |
| Frontend | Flutter | Cross-platform mobile/web UI |
| Chess Board UI | flutter_chess_board | Interactive board display |

---

## File Summary Table

| File | Type | Responsibility |
|------|------|-----------------|
| `models.py` | ORM | Database schema (Game, Analysis) |
| `schemas.py` | Validation | API request/response contracts |
| `database.py` | Config | DB initialization & session management |
| `main.py` | API | All HTTP endpoints (+ gameplay & stats) |
| `engine_service.py` | Service | Stockfish analysis logic |
| `game_service.py` | Service | Game CRUD & response formatting |
| `game_play_service.py` | Service | Real-time Stockfish gameplay & stats |
| `llm_service.py` | Service | Ollama integration |
| `redis_config.py` | Config | Redis & RQ queue setup |
| `tasks.py` | Worker | Background job execution |
| `main.dart` | UI | App entry point |
| `game.dart` | Model | Game data structures (Uploaded & Played) |
| `analysis.dart` | Model | Move analysis structures |
| `chat.dart` | Model | Chat message structures |
| `api_service.dart` | Client | HTTP communication (+ gameplay methods) |
| `home_screen.dart` | UI | Welcome screen |
| `upload_screen.dart` | UI | PGN input & upload |
| `game_analysis_screen.dart` | UI | Analysis viewer |
| `chat_screen.dart` | UI | AI coaching chat |
| `play_game_screen.dart` | UI | Live gameplay vs AI |
| `difficulty_select_screen.dart` | UI | New game settings |
| `stats_dashboard_screen.dart` | UI | User stats visualization |
