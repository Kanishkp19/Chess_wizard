import chess
import chess.engine
import chess.pgn
from typing import List, Optional, Tuple, Dict
from io import StringIO
import os
import logging
import json

from .position_classifier import PositionClassifier
from .opening_book import OpeningBook
from .external_api_service import external_api_service
import asyncio

logger = logging.getLogger(__name__)


class EngineService:
    def __init__(self):
        # Get stockfish path from env
        self.stockfish_path = os.getenv("STOCKFISH_PATH", "/opt/homebrew/bin/stockfish")
        
        # Multi-depth configuration
        self.depth_tactical = int(os.getenv("DEPTH_TACTICAL", "28"))  # Tactical positions
        self.depth_complex = int(os.getenv("DEPTH_COMPLEX", "22"))   # Complex middlegame
        self.depth_standard = int(os.getenv("DEPTH_STANDARD", "20")) # Normal positions
        self.depth_simple = int(os.getenv("DEPTH_SIMPLE", "15"))     # Simple/opening
        self.depth_endgame = int(os.getenv("DEPTH_ENDGAME", "25"))   # Endgame precision
        
        # Mistake thresholds
        self.blunder_threshold = int(os.getenv("BLUNDER_THRESHOLD", "200"))
        self.mistake_threshold = int(os.getenv("MISTAKE_THRESHOLD", "100"))
        
        # Initialize classifiers
        self.position_classifier = PositionClassifier()
        self.opening_book = OpeningBook()
        
        logger.info(f"EngineService initialized with adaptive depth analysis")
        logger.info(f"Depth range: {self.depth_simple}-{self.depth_tactical}")

    def parse_pgn(self, pgn_string: str) -> Optional[chess.pgn.Game]:
        """Parse PGN string into chess.pgn.Game object with error recovery"""
        try:
            pgn = StringIO(pgn_string)
            game = chess.pgn.read_game(pgn)
            if game:
                return game
        except Exception as e:
            logger.warning(f"Standard PGN parsing failed: {e}")
        
        try:
            return self._parse_pgn_fallback(pgn_string)
        except Exception as e2:
            logger.error(f"Fallback PGN parsing also failed: {e2}")
            return None

    def _parse_pgn_fallback(self, pgn_string: str) -> Optional[chess.pgn.Game]:
        """Fallback PGN parser"""
        try:
            import re
            moves_pattern = r'\d+\.\s*([^\s\d]+)(?:\s+([^\s\d]+))?'
            matches = re.findall(moves_pattern, pgn_string)
            
            if not matches:
                return None
            
            game = chess.pgn.Game()
            node = game
            board = chess.Board()
            moves_added = 0
            
            for white_move, black_move in matches:
                try:
                    if white_move and white_move not in ['0-1', '1-0', '1/2-1/2', '*']:
                        move = board.parse_san(white_move)
                        node = node.add_variation(move)
                        board.push(move)
                        moves_added += 1
                except Exception as e:
                    logger.debug(f"Could not parse white move '{white_move}': {e}")
                
                try:
                    if black_move and black_move not in ['0-1', '1-0', '1/2-1/2', '*']:
                        move = board.parse_san(black_move)
                        node = node.add_variation(move)
                        board.push(move)
                        moves_added += 1
                except Exception as e:
                    logger.debug(f"Could not parse black move '{black_move}': {e}")
            
            if moves_added > 0:
                logger.info(f"Fallback parser extracted {moves_added} moves")
                return game
            
            return None
        except Exception as e:
            logger.error(f"Fallback parser error: {e}")
            return None

    def evaluate_position(self, board: chess.Board, engine: chess.engine.SimpleEngine, 
                         depth: int, multipv: int = 1) -> Tuple[Optional[float], Optional[str], List[Dict]]:
        """
        Evaluate position with variable depth
        depth: analysis depth (15-30)
        multipv: number of top moves to analyze
        """
        try:
            info = engine.analyse(board, chess.engine.Limit(depth=depth), multipv=multipv)
            
            if isinstance(info, list):
                primary_info = info[0]
            else:
                primary_info = info
                info = [info]
            
            score = primary_info.get("score")
            
            if score:
                cp_score = score.relative.score(mate_score=10000)
            else:
                cp_score = None
            
            best_move = primary_info.get("pv", [None])[0]
            best_move_uci = best_move.uci() if best_move else None
            
            # Get top moves
            top_moves = []
            for idx, move_info in enumerate(info[:3]):
                move = move_info.get("pv", [None])[0]
                if move:
                    move_score = move_info.get("score")
                    if move_score:
                        move_cp = move_score.relative.score(mate_score=10000)
                        top_moves.append({
                            "move": move.uci(),
                            "eval": move_cp,
                            "rank": idx + 1
                        })
            
            return cp_score, best_move_uci, top_moves
        except Exception as e:
            logger.error(f"Error evaluating position: {e}")
            return None, None, []

    def detect_game_phase(self, board: chess.Board, move_number: int) -> str:
        """Detect game phase"""
        piece_count = len(board.piece_map())
        
        if move_number <= 12:
            return "opening"
        
        if piece_count <= 10:
            return "endgame"
        
        queens_on_board = len(board.pieces(chess.QUEEN, chess.WHITE)) + len(board.pieces(chess.QUEEN, chess.BLACK))
        if queens_on_board == 0 and piece_count <= 14:
            return "endgame"
        
        return "middlegame"

    def calculate_move_accuracy(self, eval_loss: float) -> float:
        """Calculate accuracy percentage (Lichess formula)"""
        if eval_loss <= 0:
            return 100.0
        
        import math
        accuracy = max(0, 103.1668 * math.exp(-0.04354 * eval_loss) - 3.1669)
        return round(accuracy, 1)

    def classify_move_quality(self, eval_loss: float, is_best_move: bool) -> str:
        """Classify move quality"""
        if is_best_move or eval_loss < 10:
            return "best"
        elif eval_loss < 25:
            return "excellent"
        elif eval_loss < 50:
            return "good"
        elif eval_loss < 100:
            return "inaccuracy"
        elif eval_loss < 200:
            return "mistake"
        else:
            return "blunder"

    def classify_mistake_advanced(self, eval_before: Optional[float], eval_after: Optional[float],
                                  position_classification: Dict, is_book_deviation: bool,
                                  move_number: int) -> str:
        """
        Advanced mistake classification
        Returns: 'none', 'book_deviation', 'missed_tactic', 'strategic_error', 'mistake', 'blunder'
        """
        if eval_before is None or eval_after is None:
            return "none"
        
        eval_drop = abs(eval_after - eval_before)
        
        # Book deviation (left theory too early)
        if is_book_deviation:
            return "book_deviation"
        
        # Missed tactic (large loss in tactical position)
        if position_classification.get("position_type") == "tactical" and eval_drop >= 100:
            return "missed_tactic"
        
        # Strategic error (positional mistakes in complex positions)
        if position_classification.get("position_type") == "positional_complex":
            if 50 <= eval_drop < 150:
                return "strategic_error"
        
        # Standard classification
        if eval_drop >= self.blunder_threshold:
            return "blunder"
        elif eval_drop >= self.mistake_threshold:
            return "mistake"
        elif eval_drop >= 50:
            return "inaccuracy"
        else:
            return "none"

    def classify_mistake(self, eval_before: Optional[float], eval_after: Optional[float]) -> str:
        """Legacy method for compatibility"""
        if eval_before is None or eval_after is None:
            return "none"
        
        eval_drop = abs(eval_after - eval_before)
        
        if eval_drop >= self.blunder_threshold:
            return "blunder"
        elif eval_drop >= self.mistake_threshold:
            return "mistake"
        elif eval_drop >= 50:
            return "inaccuracy"
        else:
            return "none"

    def is_critical_moment(self, eval_before: float, eval_after: float, 
                          prev_eval: Optional[float]) -> bool:
        """Detect critical turning points"""
        eval_swing = abs(eval_after - eval_before)
        
        if eval_swing > 150:
            return True
        
        if prev_eval is not None:
            if (eval_before > 100 and eval_after < -100) or (eval_before < -100 and eval_after > 100):
                return True
        
        return False

    def detect_tilt_pattern(self, analyses: List[dict], window_size: int = 5) -> Tuple[bool, Optional[int]]:
        """
        Detect psychological tilt (series of mistakes in short span)
        
        Returns: (tilt_detected, start_move_number)
        """
        if len(analyses) < window_size:
            return False, None
        
        # Check each window for concentration of mistakes
        for i in range(len(analyses) - window_size + 1):
            window = analyses[i:i + window_size]
            
            # Count mistakes in window
            mistake_count = sum(1 for a in window 
                              if a.get("mistake_type") in ["blunder", "mistake", "missed_tactic"])
            
            # If 3+ mistakes in 5 moves, it's likely tilt
            if mistake_count >= 3:
                return True, window[0].get("move_no", i+1)
        
        return False, None

    def analyze_game(self, pgn_string: str) -> List[dict]:
        """
        ENHANCED: Analyze complete game with adaptive multi-depth analysis
        """
        game = self.parse_pgn(pgn_string)
        if not game:
            raise ValueError("Invalid PGN - could not parse any moves")

        analyses = []
        board = game.board()
        
        if not os.path.exists(self.stockfish_path):
            raise FileNotFoundError(f"Stockfish not found at {self.stockfish_path}")
        
        if not os.access(self.stockfish_path, os.X_OK):
            raise PermissionError(f"Stockfish at {self.stockfish_path} is not executable")
        
        logger.info(f"Starting ADAPTIVE DEPTH analysis with Stockfish")
        
        try:
            engine = chess.engine.SimpleEngine.popen_uci(self.stockfish_path)
            logger.info("Stockfish engine started")
        except Exception as e:
            logger.error(f"Failed to start Stockfish: {e}")
            raise
        
        try:
            move_no = 0
            prev_eval = None
            
            for move in game.mainline_moves():
                try:
                    move_no += 1
                    
                    # STEP 1: Classify position to determine depth
                    position_classification = self.position_classifier.classify_position(board, move_no)
                    position_type = position_classification["position_type"]
                    recommended_depth = position_classification["recommended_depth"]
                    complexity_score = position_classification["complexity_score"]
                    is_book_position = position_classification.get("is_book_position", False)
                    
                    logger.info(f"Move {move_no}: Type={position_type}, Depth={recommended_depth}, Complexity={complexity_score}")
                    
                    # STEP 2: Evaluate with adaptive depth (get top 3 moves)
                    # Check Lichess Cloud Eval first for performance
                    cloud_eval = None
                    try:
                        # Since analyze_game is synchronous, we use asyncio.run
                        # for a single call or manage a loop. For simplicity in worker:
                        loop = asyncio.get_event_loop()
                        if loop.is_running():
                            # This shouldn't happen in a simple RQ worker but good for safety
                            import nest_asyncio
                            nest_asyncio.apply()
                        
                        cloud_eval = asyncio.run(external_api_service.get_cloud_eval(board.fen()))
                    except Exception as ce:
                        logger.debug(f"Cloud eval not available: {ce}")

                    if cloud_eval and "pvs" in cloud_eval:
                        logger.info(f"Using CLOUD EVAL for move {move_no}")
                        primary_pv = cloud_eval["pvs"][0]
                        eval_before_raw = primary_pv.get("cp")
                        best_move = primary_pv.get("pv", "").split(" ")[0] if primary_pv.get("pv") else None
                        
                        # Convert mate score if present
                        if eval_before_raw is None and "mate" in primary_pv:
                            eval_before_raw = 10000 if primary_pv["mate"] > 0 else -10000
                        
                        top_moves = []
                        for idx, pv in enumerate(cloud_eval["pvs"][:3]):
                            m_uci = pv.get("pv", "").split(" ")[0] if pv.get("pv") else None
                            if m_uci:
                                top_moves.append({
                                    "move": m_uci,
                                    "eval": pv.get("cp", 10000 if pv.get("mate", 0) > 0 else -10000),
                                    "rank": idx + 1
                                })
                    else:
                        # Fallback to local Stockfish
                        eval_before_raw, best_move, top_moves = self.evaluate_position(
                            board, engine, depth=recommended_depth, multipv=3
                        )
                    
                    # Normalize eval_before to White's perspective
                    # Before odd moves (1, 3, 5...) it's White to move, score is already from White's view
                    # Before even moves (2, 4, 6...) it's Black to move, score needs negation
                    if eval_before_raw is not None:
                        is_white_to_move = (move_no % 2 == 1)
                        eval_before = eval_before_raw if is_white_to_move else -eval_before_raw
                    else:
                        eval_before = None
                    
                    # STEP 3: Make player's move
                    player_move_uci = move.uci()
                    is_best = (player_move_uci == best_move)
                    
                    # Check if book move
                    is_book_move = self.opening_book.is_book_move(board, move, move_no)
                    
                    # Check for book deviation
                    book_deviation = None
                    if move_no <= 12 and best_move:
                        best_move_obj = chess.Move.from_uci(best_move)
                        book_deviation = self.opening_book.detect_book_deviation(
                            board, move, best_move_obj, move_no
                        )
                    
                    board.push(move)
                    
                    # STEP 4: Evaluate after move
                    # After the move, the opponent is to move
                    # So we get the score from opponent's view and negate to get White's perspective
                    eval_after_raw, _, _ = self.evaluate_position(
                        board, engine, depth=recommended_depth, multipv=1
                    )
                    
                    # After odd moves (1, 3, 5...) Black is now to move, negate to get White's view
                    # After even moves (2, 4, 6...) White is now to move, score is already White's view
                    if eval_after_raw is not None:
                        was_white_move = (move_no % 2 == 1)
                        eval_after = -eval_after_raw if was_white_move else eval_after_raw
                    else:
                        eval_after = None
                    
                    # STEP 5: Calculate metrics
                    eval_loss = 0.0
                    if eval_before is not None and eval_after is not None:
                        is_white_move = (move_no % 2 == 1)
                        if is_white_move:
                            eval_loss = max(0, eval_before - eval_after)
                        else:
                            # For Black moves, loss is positive if White's advantage increases
                            eval_loss = max(0, eval_after - eval_before)
                    
                    move_accuracy = self.calculate_move_accuracy(eval_loss)
                    move_quality = self.classify_move_quality(eval_loss, is_best)
                    
                    # STEP 6.5: Fetch Master Data for non-best moves in opening
                    master_data_insight = None
                    if move_no <= 15 and not is_best:
                        try:
                            master_data_insight = asyncio.run(external_api_service.get_opening_stats(board.fen()))
                        except Exception as me:
                            logger.debug(f"Master stats not available: {me}")

                    # STEP 6.6: Generate Deep Thinking GM Analysis (Stored for LLM context)
                    # We store the raw data for now, the LLM will use it during chat/summary
                    
                    # STEP 7: Advanced mistake classification
                    mistake_type_advanced = self.classify_mistake_advanced(
                        eval_before, eval_after, position_classification,
                        book_deviation is not None, move_no
                    )
                    
                    # Legacy mistake type
                    mistake_type_legacy = self.classify_mistake(eval_before, eval_after)
                    
                    # Critical moment detection
                    critical = 1 if self.is_critical_moment(eval_before, eval_after, prev_eval) else 0
                    
                    # Detect game phase
                    game_phase = self.detect_game_phase(board, move_no)
                    
                    # STEP 7: Generate enhanced comment
                    comment = self.generate_advanced_comment(
                        player_move_uci, best_move, move_quality, 
                        eval_before, eval_after, eval_loss, game_phase, 
                        critical, position_type, book_deviation
                    )
                    
                    # STEP 8: Store analysis
                    analyses.append({
                        "move_no": move_no,
                        "fen": board.fen(),
                        "player_move": player_move_uci,
                        "best_move": best_move,
                        "eval_before": eval_before,
                        "eval_after": eval_after,
                        "eval_loss": round(eval_loss, 1),
                        "accuracy": move_accuracy,
                        "move_quality": move_quality,
                        "mistake_type": mistake_type_advanced,  # Use advanced classification
                        "game_phase": game_phase,
                        # NEW FIELDS
                        "position_type": position_type,
                        "complexity_score": complexity_score,
                        "analysis_depth": recommended_depth,
                        "is_book_move": 1 if is_book_move else 0,
                        "is_critical_moment": critical,
                        "top_moves": json.dumps(top_moves) if top_moves else None,
                        "comment": comment,
                        "master_moves": json.dumps(master_data_insight.get("moves", [])[:3]) if master_data_insight else None
                    })
                    
                    prev_eval = eval_after
                    
                except Exception as e:
                    logger.warning(f"Error analyzing move {move_no}: {e}")
                    continue
            
            if not analyses:
                raise ValueError("No valid moves analyzed")
            
            # STEP 9: Detect tilt pattern
            tilt_detected, tilt_start = self.detect_tilt_pattern(analyses)
            if tilt_detected:
                logger.info(f"Tilt pattern detected starting at move {tilt_start}")
                # Mark tilt moves
                if tilt_start:
                    for analysis in analyses:
                        if analysis["move_no"] >= tilt_start and analysis["move_no"] < tilt_start + 5:
                            if analysis["mistake_type"] in ["mistake", "blunder"]:
                                analysis["mistake_type"] = "time_trouble"  # Mark as psychological error
            
            return analyses
            
        finally:
            try:
                engine.quit()
                logger.info("Stockfish engine closed")
            except Exception as e:
                logger.warning(f"Error closing engine: {e}")

    def generate_advanced_comment(self, player_move: str, best_move: Optional[str], 
                                  move_quality: str, eval_before: Optional[float], 
                                  eval_after: Optional[float], eval_loss: float,
                                  game_phase: str, is_critical: int, 
                                  position_type: str, book_deviation: Optional[Dict]) -> str:
        """Generate advanced comment with position context"""
        
        # Best moves
        if move_quality == "best":
            if position_type == "tactical":
                return "Best move! Excellent tactical vision."
            elif position_type == "endgame":
                return "Best move! Precise endgame technique."
            return "Best move!"
        
        elif move_quality == "excellent":
            return f"Excellent move! Only {eval_loss:.0f}cp from perfect."
        
        elif move_quality == "good":
            return f"Good move. Lost {eval_loss:.0f}cp but maintains balance."
        
        # Mistakes with context
        comment = ""
        if is_critical:
            comment = "âš ï¸ CRITICAL MOMENT! "
        
        # Book deviation
        if book_deviation:
            comment += f"â�œï¸ {book_deviation['message']}. "
            if best_move:
                comment += f"Theory suggests {best_move}. "
            return comment
        
        # Tactical mistakes
        if position_type == "tactical":
            if move_quality == "blunder":
                comment += f"Tactical blunder!! Missed critical tactic. "
            elif move_quality == "mistake":
                comment += f"Tactical mistake! "
            elif move_quality == "inaccuracy":
                comment += f"Tactical inaccuracy. "
        else:
            # Positional mistakes
            if move_quality == "blunder":
                comment += f"Strategic blunder!! "
            elif move_quality == "mistake":
                comment += f"Positional mistake! "
            elif move_quality == "inaccuracy":
                comment += f"Minor inaccuracy. "
        
        if best_move:
            comment += f"Better was {best_move}. "
        
        comment += f"Lost {eval_loss:.0f}cp"
        
        # Add position context
        if position_type == "tactical":
            comment += " (tactical position)"
        elif position_type == "endgame":
            comment += " (endgame precision needed)"
        
        if eval_after is not None:
            if eval_after > 150:
                comment += f" (White winning: +{eval_after/100:.1f})"
            elif eval_after < -150:
                comment += f" (Black winning: {eval_after/100:.1f})"
        
        return comment

    def estimate_rating(self, accuracy: float, acpl: float, blunder_rate: float = 0.0) -> float:
        """
        Estimate ELO rating based on ACPL, accuracy, and blunder rate.
        This is an approximation based on common engine-to-elo mappings.
        """
        # Base formula: 2800 is a theoretical maximum for perfect play
        # Accuracy contributes positively, ACPL and BlunderRate contribute negatively
        
        # Simplified linear model (tuning values):
        # 100% accuracy, 0 ACPL -> ~2800
        # 50% accuracy, 100 ACPL -> ~1000
        
        rating = 1000 + (accuracy * 20.0) - (acpl * 5.0) - (blunder_rate * 200.0)
        
        # Clamp to reasonable range
        return round(max(400, min(3200, rating)), 0)

    def calculate_summary(self, analyses: List[dict]) -> dict:
        """Calculate enhanced summary with advanced metrics"""
        # ... (existing code)
        white_moves = []
        black_moves = []
        
        opening_accuracies = []
        middlegame_accuracies = []
        endgame_accuracies = []
        
        move_quality_counts = {
            "best": 0, "excellent": 0, "good": 0,
            "inaccuracy": 0, "mistake": 0, "blunder": 0
        }
        
        # Advanced mistake counts
        advanced_mistake_counts = {
            "book_deviation": 0,
            "missed_tactic": 0,
            "strategic_error": 0,
            "time_trouble": 0
        }
        
        critical_moments = []
        biggest_mistake_move = None
        biggest_mistake_loss = 0
        
        for analysis in analyses:
            move_no = analysis.get("move_no", 0)
            accuracy = analysis.get("accuracy", 0)
            move_quality = analysis.get("move_quality", "good")
            game_phase = analysis.get("game_phase", "middlegame")
            eval_loss = analysis.get("eval_loss", 0)
            is_critical = analysis.get("is_critical_moment", 0)
            mistake_type = analysis.get("mistake_type", "none")
            
            # Separate white/black
            if move_no % 2 == 1:
                white_moves.append(accuracy)
            else:
                black_moves.append(accuracy)
            
            # Track by phase
            if game_phase == "opening":
                opening_accuracies.append(accuracy)
            elif game_phase == "middlegame":
                middlegame_accuracies.append(accuracy)
            elif game_phase == "endgame":
                endgame_accuracies.append(accuracy)
            
            # Count move qualities
            if move_quality in move_quality_counts:
                move_quality_counts[move_quality] += 1
            
            # Count advanced mistakes
            if mistake_type in advanced_mistake_counts:
                advanced_mistake_counts[mistake_type] += 1
            
            # Critical moments
            if is_critical:
                critical_moments.append(move_no)
            
            # Biggest mistake
            if eval_loss > biggest_mistake_loss:
                biggest_mistake_loss = eval_loss
                biggest_mistake_move = move_no
        
        # Calculate ACPL
        total_eval_drops = [a.get("eval_loss", 0) for a in analyses]
        acpl = sum(total_eval_drops) / len(total_eval_drops) if total_eval_drops else 0.0

        # Calculate blunder rate (blunders per 100 moves)
        total_moves = len(analyses)
        blunder_rate = (move_quality_counts["blunder"] / total_moves) if total_moves > 0 else 0
        
        # Calculate averages
        white_accuracy = round(sum(white_moves) / len(white_moves), 1) if white_moves else 0
        black_accuracy = round(sum(black_moves) / len(black_moves), 1) if black_moves else 0
        
        # Estimate ELO (for the player - assuming we know who it is, or just general performance)
        # If it's a game analysis, we might want to estimate for both or a specific side
        estimated_elo = self.estimate_rating(max(white_accuracy, black_accuracy), acpl, blunder_rate)
        
        opening_acc = round(sum(opening_accuracies) / len(opening_accuracies), 1) if opening_accuracies else None
        middlegame_acc = round(sum(middlegame_accuracies) / len(middlegame_accuracies), 1) if middlegame_accuracies else None
        endgame_acc = round(sum(endgame_accuracies) / len(endgame_accuracies), 1) if endgame_accuracies else None
        
        # Detect tilt
        tilt_detected, tilt_start = self.detect_tilt_pattern(analyses)
        
        return {
            "acpl": round(acpl, 2),
            "white_accuracy": white_accuracy,
            "black_accuracy": black_accuracy,
            "blunders": move_quality_counts["blunder"],
            "mistakes": move_quality_counts["mistake"],
            "inaccuracies": move_quality_counts["inaccuracy"],
            "good_moves": move_quality_counts["good"],
            "excellent_moves": move_quality_counts["excellent"],
            "best_moves": move_quality_counts["best"],
            # Advanced metrics
            "book_deviations": advanced_mistake_counts["book_deviation"],
            "missed_tactics": advanced_mistake_counts["missed_tactic"],
            "strategic_errors": advanced_mistake_counts["strategic_error"],
            "time_trouble_mistakes": advanced_mistake_counts["time_trouble"],
            "opening_accuracy": opening_acc,
            "middlegame_accuracy": middlegame_acc,
            "endgame_accuracy": endgame_acc,
            "critical_moments": critical_moments,
            "key_mistake_move": biggest_mistake_move,
            "tilt_detected": tilt_detected,
            "tilt_start_move": tilt_start,
            "estimated_elo": estimated_elo
        }

    def extract_puzzles(self, analyses: List[dict], user_id: str, game_id: str) -> List[dict]:
        """
        Extract significant blunders from analysis data to create puzzles.
        """
        puzzles = []
        for i, analysis in enumerate(analyses):
            if analysis.get("move_quality") == "blunder" and analysis.get("eval_loss", 0) >= 2.0:
                # Check if top_moves is available to verify solution clarity
                top_moves = []
                try:
                    import json
                    if analysis.get("top_moves"):
                        top_moves = json.loads(analysis["top_moves"])
                except:
                    pass
                
                # If best move is way better than 2nd best, it's a good puzzle
                if len(top_moves) >= 2:
                    best_eval = top_moves[0].get("eval", 0)
                    second_best_eval = top_moves[1].get("eval", 0)
                    
                    # Gap of at least 1.0 (100cp) makes for a clear solution
                    if abs(best_eval - second_best_eval) >= 1.0:
                        # FEN for the puzzle should be the position BEFORE the blunder
                        puzzle_fen = analyses[i-1]["fen"] if i > 0 else "startpos"
                        
                        puzzles.append({
                            "user_id": user_id,
                            "game_id": game_id,
                            "fen": puzzle_fen,
                            "player_move": analysis["player_move"],
                            "best_move": analysis.get("best_move"),
                            "eval_loss": analysis.get("eval_loss"),
                            "game_phase": analysis.get("game_phase"),
                            "motif_type": analysis.get("mistake_type")
                        })
        return puzzles