import sqlite3
import uuid

def populate_puzzles():
    conn = sqlite3.connect('/Users/kanishk_pandey/Desktop/chess_wizard/backend/chess_coach.db')
    cursor = conn.cursor()
    
    # Clear existing puzzles
    cursor.execute("DELETE FROM personalized_puzzles")
    
    # Fetch blunders from analyses with the PREVIOUS move's FEN
    cursor.execute("""
        SELECT a1.game_id, 
               (SELECT a2.fen FROM analyses a2 WHERE a2.game_id = a1.game_id AND a2.move_no = a1.move_no - 1) as prev_fen,
               a1.player_move, a1.best_move, a1.eval_loss, a1.game_phase 
        FROM analyses a1
        WHERE a1.eval_loss >= 2.0 AND a1.best_move IS NOT NULL 
        LIMIT 10
    """)
    blunders = cursor.fetchall()
    
    if not blunders:
        print("No blunders found in analyses to create puzzles.")
        return

    # User ID for the puzzles
    user_id = "default_user"
    
    # Insert into personalized_puzzles
    count = 0
    for game_id, prev_fen, player_move, best_move, eval_loss, game_phase in blunders:
        fen = prev_fen if prev_fen else "startpos"
        cursor.execute("""
            INSERT INTO personalized_puzzles 
            (user_id, game_id, fen, player_move, best_move, eval_loss, game_phase, is_solved, created_at) 
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
        """, (user_id, game_id, fen, player_move, best_move, eval_loss, game_phase, 0))
        count += 1
    
    conn.commit()
    conn.close()
    print(f"Successfully populated {count} puzzles with corrected FENs.")

if __name__ == "__main__":
    populate_puzzles()
