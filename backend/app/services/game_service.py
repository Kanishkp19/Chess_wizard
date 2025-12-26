from sqlalchemy.orm import Session
from typing import Optional, List, Dict
from ..models import Game, Analysis, AnalysisStatus
from ..schemas import GameUpload, GameResponse, AnalysisSummary, AnalysisItem
from .engine_service import EngineService
import logging

logger = logging.getLogger(__name__)


class GameService:
    def __init__(self):
        self.engine_service = EngineService()

    def create_game(self, db: Session, game_data: GameUpload) -> Game:
        """Create a new game in the database"""
        game = Game(
            pgn=game_data.pgn,
            initial_fen=game_data.initial_fen,
            time_control=game_data.time_control,
            analysis_status=AnalysisStatus.none
        )
        db.add(game)
        db.commit()
        db.refresh(game)
        return game

    def get_game(self, db: Session, game_id: str) -> Optional[Game]:
        """Retrieve a game by ID"""
        return db.query(Game).filter(Game.id == game_id).first()

    def update_analysis_status(self, db: Session, game_id: str, status: AnalysisStatus) -> bool:
        """Update the analysis status of a game"""
        game = self.get_game(db, game_id)
        if not game:
            return False
        
        game.analysis_status = status
        db.commit()
        return True

    def save_accuracy_to_game(self, db: Session, game_id: str, 
                             white_accuracy: float, black_accuracy: float) -> bool:
        """Save calculated accuracy percentages to game record"""
        game = self.get_game(db, game_id)
        if not game:
            return False
        
        game.white_accuracy = white_accuracy
        game.black_accuracy = black_accuracy
        db.commit()
        return True

    def get_game_response(self, db: Session, game_id: str) -> Optional[GameResponse]:
        """Get complete game response with enhanced analysis"""
        game = self.get_game(db, game_id)
        if not game:
            return None

        # Get analyses
        analyses = db.query(Analysis).filter(Analysis.game_id == game_id).order_by(Analysis.move_no).all()

        # Calculate enhanced summary if analyses exist
        analysis_summary = None
        if analyses:
            analyses_dict = [
                {
                    "move_no": a.move_no,
                    "mistake_type": a.mistake_type.value,
                    "move_quality": a.move_quality.value if a.move_quality else "good",
                    "accuracy": a.accuracy,
                    "eval_before": a.eval_before,
                    "eval_after": a.eval_after,
                    "eval_loss": a.eval_loss,
                    "game_phase": a.game_phase.value if a.game_phase else "middlegame",
                    "is_critical_moment": a.is_critical_moment
                }
                for a in analyses
            ]
            summary_dict = self.engine_service.calculate_summary(analyses_dict)
            
            # Add strengths and weaknesses analysis
            summary_dict["strengths"] = self._analyze_strengths(analyses_dict, summary_dict)
            summary_dict["weaknesses"] = self._analyze_weaknesses(analyses_dict, summary_dict)
            
            analysis_summary = AnalysisSummary(**summary_dict)

        # Convert analyses to schema
        annotations = [AnalysisItem.model_validate(a) for a in analyses]

        return GameResponse(
            game_id=game.id,
            pgn=game.pgn,
            analysis_status=game.analysis_status,
            created_at=game.created_at,
            analysis_summary=analysis_summary,
            annotations=annotations,
            game_summary=game.game_summary
        )

    def _analyze_strengths(self, analyses: List[Dict], summary: Dict) -> str:
        """Identify player's strengths from the game"""
        strengths = []
        
        # Check opening performance
        opening_acc = summary.get("opening_accuracy")
        if opening_acc and opening_acc > 90:
            strengths.append("Strong opening preparation")
        
        # Check if they found best moves
        best_moves = summary.get("best_moves", 0)
        excellent_moves = summary.get("excellent_moves", 0)
        total_good = best_moves + excellent_moves
        
        if total_good > len(analyses) * 0.6:  # More than 60% great moves
            strengths.append("Excellent move selection")
        
        # Check endgame
        endgame_acc = summary.get("endgame_accuracy")
        if endgame_acc and endgame_acc > 85:
            strengths.append("Solid endgame technique")
        
        if not strengths:
            strengths.append("Consistent play overall")
        
        return ", ".join(strengths)

    def _analyze_weaknesses(self, analyses: List[Dict], summary: Dict) -> str:
        """Identify player's weaknesses from the game"""
        weaknesses = []
        
        blunders = summary.get("blunders", 0)
        mistakes = summary.get("mistakes", 0)
        
        # Too many tactical errors
        if blunders >= 2:
            weaknesses.append("Tactical awareness")
        elif mistakes >= 3:
            weaknesses.append("Calculation accuracy")
        
        # Check phase weaknesses
        opening_acc = summary.get("opening_accuracy")
        middlegame_acc = summary.get("middlegame_accuracy")
        endgame_acc = summary.get("endgame_accuracy")
        
        if opening_acc and opening_acc < 75:
            weaknesses.append("Opening theory")
        
        if middlegame_acc and middlegame_acc < 70:
            weaknesses.append("Middlegame planning")
        
        if endgame_acc and endgame_acc < 75:
            weaknesses.append("Endgame conversion")
        
        # Check for critical moment mistakes
        critical_moments = summary.get("critical_moments", [])
        if len(critical_moments) >= 2:
            weaknesses.append("Decision-making under pressure")
        
        if not weaknesses:
            weaknesses.append("Minor calculation errors")
        
        return ", ".join(weaknesses)

    def get_analysis_for_llm(self, db: Session, game_id: str) -> Optional[Dict]:
        """
        Get formatted analysis data for LLM to generate game summary
        Returns structured data that LLM can understand
        """
        game = self.get_game(db, game_id)
        if not game:
            return None
        
        analyses = db.query(Analysis).filter(Analysis.game_id == game_id).order_by(Analysis.move_no).all()
        if not analyses:
            return None
        
        # Calculate summary
        analyses_dict = [
            {
                "move_no": a.move_no,
                "move_quality": a.move_quality.value if a.move_quality else "good",
                "accuracy": a.accuracy,
                "eval_loss": a.eval_loss,
                "game_phase": a.game_phase.value if a.game_phase else "middlegame",
                "is_critical_moment": a.is_critical_moment,
                "player_move": a.player_move,
                "best_move": a.best_move
            }
            for a in analyses
        ]
        summary = self.engine_service.calculate_summary(analyses_dict)
        
        # Get key mistakes (biggest blunders/mistakes)
        key_mistakes = []
        for a in analyses:
            if a.mistake_type.value in ["blunder", "mistake"] and a.eval_loss and a.eval_loss > 100:
                key_mistakes.append({
                    "move_no": a.move_no,
                    "player_move": a.player_move,
                    "best_move": a.best_move,
                    "eval_loss": a.eval_loss,
                    "mistake_type": a.mistake_type.value,
                    "game_phase": a.game_phase.value if a.game_phase else "middlegame"
                })
        
        # Sort by eval_loss and take top 3
        key_mistakes.sort(key=lambda x: x["eval_loss"], reverse=True)
        key_mistakes = key_mistakes[:3]
        
        return {
            "game_id": game_id,
            "pgn": game.pgn,
            "white_accuracy": summary.get("white_accuracy", 0),
            "black_accuracy": summary.get("black_accuracy", 0),
            "opening_accuracy": summary.get("opening_accuracy"),
            "middlegame_accuracy": summary.get("middlegame_accuracy"),
            "endgame_accuracy": summary.get("endgame_accuracy"),
            "blunders": summary.get("blunders", 0),
            "mistakes": summary.get("mistakes", 0),
            "inaccuracies": summary.get("inaccuracies", 0),
            "best_moves": summary.get("best_moves", 0),
            "critical_moments": summary.get("critical_moments", []),
            "key_mistakes": key_mistakes,
            "strengths": self._analyze_strengths(analyses_dict, summary),
            "weaknesses": self._analyze_weaknesses(analyses_dict, summary)
        }