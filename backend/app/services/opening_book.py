"""
Opening book service for chess analysis
"""
import chess
import chess.polyglot
import os
from typing import Optional, Dict
import logging

logger = logging.getLogger(__name__)

class OpeningBook:
    """Manages opening book access and theory checking"""
    
    def __init__(self):
        # In a real app, we would load a .bin polyglot book
        # For this version, we'll use a simplified check or empty book if file not found
        self.book_path = os.getenv("OPENING_BOOK_PATH", "backend/app/data/book.bin")
        self.book = None
        
        if os.path.exists(self.book_path):
            try:
                self.book = chess.polyglot.open_reader(self.book_path)
                logger.info(f"Loaded opening book from {self.book_path}")
            except Exception as e:
                logger.warning(f"Could not load opening book: {e}")
                self.book = None
        else:
            logger.info("No opening book found (this is normal for dev environment)")
    
    def is_book_move(self, board: chess.Board, move: chess.Move, move_no: int) -> bool:
        """Check if move is in opening book"""
        if not self.book or move_no > 15:
            return False
            
        try:
            for entry in self.book.find_all(board):
                if entry.move == move:
                    return True
        except Exception:
            pass
            
        return False
        
    def detect_book_deviation(self, board: chess.Board, played_move: chess.Move, 
                             best_move: chess.Move, move_no: int) -> Optional[Dict]:
        """
        Detect if player left book theory
        Returns dict with deviation details or None
        """
        if not self.book or move_no > 15:
            return None
            
        # Check if we were in book before this move
        in_book_before = False
        try:
            # Check if there are ANY entries for current position
            if any(self.book.find_all(board)):
                in_book_before = True
        except Exception:
            pass
            
        if not in_book_before:
            return None
            
        # Check if played move is in book
        is_book = self.is_book_move(board, played_move, move_no)
        
        if not is_book:
            # We left book!
            # Find what book moves were available
            book_moves = []
            try:
                for entry in self.book.find_all(board):
                    book_moves.append(entry.move.uci())
            except Exception:
                pass
                
            if book_moves:
                return {
                    "type": "book_deviation",
                    "message": "Left opening theory",
                    "book_moves": book_moves
                }
                
        return None