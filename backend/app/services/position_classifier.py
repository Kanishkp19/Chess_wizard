"""
Position classification service for advanced chess analysis
Detects tactical vs positional positions, opening book moves, etc.
"""
import chess
import chess.polyglot
from typing import Dict, List, Tuple, Optional
import logging

logger = logging.getLogger(__name__)


class PositionClassifier:
    """Classifies chess positions to determine optimal analysis depth and type"""
    
    def __init__(self):
        # Thresholds for position complexity
        self.TACTICAL_THRESHOLD = 3  # Number of tactical features to consider tactical
        self.SIMPLE_PIECE_THRESHOLD = 10  # Positions with fewer pieces are simpler
        
    def classify_position(self, board: chess.Board, move_number: int) -> Dict:
        """
        Main classification method - returns comprehensive position analysis
        
        Returns dict with:
        - position_type: 'tactical', 'positional', 'endgame', 'opening'
        - complexity_score: 0-10 (higher = more complex)
        - recommended_depth: suggested analysis depth
        - features: list of detected features
        """
        features = []
        complexity_score = 5  # Base complexity
        
        # Check if opening (book territory)
        is_opening = self._is_opening_position(board, move_number)
        if is_opening:
            features.append("opening_theory")
            return {
                "position_type": "opening",
                "complexity_score": 3,
                "recommended_depth": 15,  # Lower depth for openings
                "features": features,
                "is_book_position": True
            }
        
        # Detect tactical features
        tactical_features = self._detect_tactical_features(board)
        features.extend(tactical_features)
        
        # Detect positional features
        positional_features = self._detect_positional_features(board)
        features.extend(positional_features)
        
        # Calculate complexity
        piece_count = len(board.piece_map())
        
        # Endgame detection
        if piece_count <= 10:
            queens = len(board.pieces(chess.QUEEN, chess.WHITE)) + len(board.pieces(chess.QUEEN, chess.BLACK))
            if queens == 0:
                return {
                    "position_type": "endgame",
                    "complexity_score": 4,
                    "recommended_depth": 25,  # Higher depth for precise endgames
                    "features": features,
                    "is_book_position": False
                }
        
        # Tactical position (hanging pieces, checks, captures available)
        if len(tactical_features) >= self.TACTICAL_THRESHOLD:
            complexity_score = 8 + len(tactical_features)
            return {
                "position_type": "tactical",
                "complexity_score": min(10, complexity_score),
                "recommended_depth": 28,  # Maximum depth for tactics
                "features": features,
                "is_book_position": False
            }
        
        # Complex middlegame
        if piece_count > 20 and len(features) > 3:
            complexity_score = 7
            return {
                "position_type": "positional_complex",
                "complexity_score": complexity_score,
                "recommended_depth": 22,
                "features": features,
                "is_book_position": False
            }
        
        # Simple position (fewer pieces, fewer features)
        if piece_count < self.SIMPLE_PIECE_THRESHOLD and len(tactical_features) == 0:
            return {
                "position_type": "positional_simple",
                "complexity_score": 3,
                "recommended_depth": 15,
                "features": features,
                "is_book_position": False
            }
        
        # Default: standard positional
        return {
            "position_type": "positional",
            "complexity_score": 5,
            "recommended_depth": 20,
            "features": features,
            "is_book_position": False
        }
    
    def _is_opening_position(self, board: chess.Board, move_number: int) -> bool:
        """Check if position is likely still in opening book"""
        # Simple heuristic: first 10-12 moves with many pieces
        piece_count = len(board.piece_map())
        return move_number <= 12 and piece_count >= 28
    
    def _detect_tactical_features(self, board: chess.Board) -> List[str]:
        """Detect tactical motifs in the position"""
        features = []
        
        # Check for checks
        if board.is_check():
            features.append("check")
        
        # Detect hanging pieces (undefended pieces that can be captured)
        hanging_pieces = self._find_hanging_pieces(board)
        if hanging_pieces:
            features.append(f"hanging_pieces_{len(hanging_pieces)}")
        
        # Detect pins
        pins = self._detect_pins(board)
        if pins:
            features.append(f"pins_{len(pins)}")
        
        # Detect forks (pieces attacking multiple pieces)
        forks = self._detect_forks(board)
        if forks:
            features.append(f"forks_{len(forks)}")
        
        # Detect pieces under attack
        attacked_pieces = self._count_attacked_pieces(board)
        if attacked_pieces >= 2:
            features.append(f"attacked_pieces_{attacked_pieces}")
        
        # Detect back rank weaknesses
        if self._has_back_rank_weakness(board):
            features.append("back_rank_weakness")
        
        return features
    
    def _detect_positional_features(self, board: chess.Board) -> List[str]:
        """Detect positional/strategic features"""
        features = []
        
        # Detect pawn structure issues
        isolated_pawns = self._count_isolated_pawns(board)
        if isolated_pawns >= 2:
            features.append(f"isolated_pawns_{isolated_pawns}")
        
        doubled_pawns = self._count_doubled_pawns(board)
        if doubled_pawns >= 2:
            features.append(f"doubled_pawns_{doubled_pawns}")
        
        # Detect open files
        open_files = self._count_open_files(board)
        if open_files >= 2:
            features.append(f"open_files_{open_files}")
        
        # Detect piece activity
        if self._has_passive_pieces(board):
            features.append("passive_pieces")
        
        return features
    
    def _find_hanging_pieces(self, board: chess.Board) -> List[chess.Square]:
        """Find pieces that are attacked and not defended"""
        hanging = []
        color = board.turn
        
        for square in chess.SQUARES:
            piece = board.piece_at(square)
            if piece and piece.color == color:
                # Check if attacked by opponent
                if board.is_attacked_by(not color, square):
                    # Check if defended by own pieces
                    if not board.is_attacked_by(color, square):
                        hanging.append(square)
        
        return hanging
    
    def _detect_pins(self, board: chess.Board) -> List[Tuple[chess.Square, chess.Square]]:
        """Detect pinned pieces (simplified detection)"""
        pins = []
        color = board.turn
        king_square = board.king(color)
        
        # Check for pins along ranks, files, and diagonals to king
        for square in chess.SQUARES:
            piece = board.piece_at(square)
            if piece and piece.color == color and square != king_square:
                # Check if removing this piece would expose king to attack
                board.remove_piece_at(square)
                if board.is_attacked_by(not color, king_square):
                    pins.append((square, king_square))
                board.set_piece_at(square, piece)
        
        return pins
    
    def _detect_forks(self, board: chess.Board) -> List[chess.Square]:
        """Detect pieces that attack multiple opponent pieces"""
        forks = []
        color = board.turn
        
        for square in chess.SQUARES:
            piece = board.piece_at(square)
            if piece and piece.color == color:
                # Count how many opponent pieces this piece attacks
                attacked_count = 0
                for target_square in chess.SQUARES:
                    target_piece = board.piece_at(target_square)
                    if target_piece and target_piece.color != color:
                        if square in board.attackers(color, target_square):
                            attacked_count += 1
                
                if attacked_count >= 2:
                    forks.append(square)
        
        return forks
    
    def _count_attacked_pieces(self, board: chess.Board) -> int:
        """Count valuable pieces under attack"""
        count = 0
        color = board.turn
        
        for square in chess.SQUARES:
            piece = board.piece_at(square)
            if piece and piece.color == color:
                # Only count valuable pieces (not pawns)
                if piece.piece_type != chess.PAWN:
                    if board.is_attacked_by(not color, square):
                        count += 1
        
        return count
    
    def _has_back_rank_weakness(self, board: chess.Board) -> bool:
        """Detect back rank mating threats"""
        color = board.turn
        king_square = board.king(color)
        
        if not king_square:
            return False
        
        # Check if king is on back rank
        rank = chess.square_rank(king_square)
        if (color == chess.WHITE and rank != 0) or (color == chess.BLACK and rank != 7):
            return False
        
        # Check if king has escape squares
        king_file = chess.square_file(king_square)
        escape_squares = []
        
        for file_offset in [-1, 0, 1]:
            new_file = king_file + file_offset
            if 0 <= new_file <= 7:
                escape_square = chess.square(new_file, rank + (1 if color == chess.WHITE else -1))
                if board.piece_at(escape_square) is None or board.piece_at(escape_square).color != color:
                    escape_squares.append(escape_square)
        
        # If no escape squares, it's a weakness
        return len(escape_squares) == 0
    
    def _count_isolated_pawns(self, board: chess.Board) -> int:
        """Count isolated pawns for both sides"""
        count = 0
        
        for color in [chess.WHITE, chess.BLACK]:
            pawns_by_file = [[] for _ in range(8)]
            
            # Group pawns by file
            for square in board.pieces(chess.PAWN, color):
                file = chess.square_file(square)
                pawns_by_file[file].append(square)
            
            # Check each file for isolation
            for file in range(8):
                if pawns_by_file[file]:
                    # Check if adjacent files have pawns
                    has_neighbor = False
                    if file > 0 and pawns_by_file[file - 1]:
                        has_neighbor = True
                    if file < 7 and pawns_by_file[file + 1]:
                        has_neighbor = True
                    
                    if not has_neighbor:
                        count += len(pawns_by_file[file])
        
        return count
    
    def _count_doubled_pawns(self, board: chess.Board) -> int:
        """Count doubled pawns for both sides"""
        count = 0
        
        for color in [chess.WHITE, chess.BLACK]:
            pawns_by_file = [0] * 8
            
            for square in board.pieces(chess.PAWN, color):
                file = chess.square_file(square)
                pawns_by_file[file] += 1
            
            # Count files with more than one pawn
            for file_count in pawns_by_file:
                if file_count > 1:
                    count += (file_count - 1)
        
        return count
    
    def _count_open_files(self, board: chess.Board) -> int:
        """Count open files (no pawns)"""
        open_files = 0
        
        for file in range(8):
            has_pawn = False
            for rank in range(8):
                square = chess.square(file, rank)
                piece = board.piece_at(square)
                if piece and piece.piece_type == chess.PAWN:
                    has_pawn = True
                    break
            
            if not has_pawn:
                open_files += 1
        
        return open_files
    
    def _has_passive_pieces(self, board: chess.Board) -> bool:
        """Detect if side has pieces with limited mobility"""
        color = board.turn
        total_mobility = 0
        piece_count = 0
        
        for square in chess.SQUARES:
            piece = board.piece_at(square)
            if piece and piece.color == color and piece.piece_type != chess.PAWN:
                # Count legal moves for this piece
                moves = [m for m in board.legal_moves if m.from_square == square]
                total_mobility += len(moves)
                piece_count += 1
        
        # Average mobility per piece
        if piece_count > 0:
            avg_mobility = total_mobility / piece_count
            return avg_mobility < 3  # Less than 3 moves per piece on average
        
        return False