import aiohttp
import logging
import os
from typing import Optional, Dict, List

logger = logging.getLogger(__name__)


class LLMService:
    def __init__(self):
        self.base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
        self.model = os.getenv("OLLAMA_MODEL", "llama3.1:8b")
        self.timeout = int(os.getenv("OLLAMA_TIMEOUT", "60"))

    # -------------------------
    # HEALTH CHECK
    # -------------------------
    async def check_ollama_health(self) -> bool:
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"{self.base_url}/api/tags",
                    timeout=aiohttp.ClientTimeout(total=5),
                ) as response:
                    return response.status == 200
        except Exception as e:
            logger.error(f"Ollama health check failed: {e}")
            return False

    # -------------------------
    # RESPONSE GENERATION
    # -------------------------
    async def generate_response(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
    ) -> str:
        payload = {
            "model": self.model,
            "prompt": prompt,
            "stream": False,
        }

        if system_prompt:
            payload["system"] = system_prompt

        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    f"{self.base_url}/api/generate",
                    json=payload,
                    timeout=aiohttp.ClientTimeout(total=self.timeout),
                ) as response:
                    if response.status == 200:
                        result = await response.json()
                        return result.get("response", "").strip()

                    error_text = await response.text()
                    logger.error(
                        f"Ollama API error {response.status}: {error_text}"
                    )
                    return "AI coach encountered an internal error."

        except aiohttp.ClientConnectorError:
            logger.error("Cannot connect to Ollama. Is it running?")
            return "AI coach is offline. Please start Ollama."

        except Exception as e:
            logger.exception("Unexpected LLM error")
            return f"LLM error: {str(e)}"

    # -------------------------
    # ENHANCED PROMPT BUILDERS
    # -------------------------
    
    def build_game_summary_prompt(self, analysis_data: Dict) -> str:
        """
        Build comprehensive game summary prompt with accuracy stats
        Like Lichess post-game analysis
        """
        white_acc = analysis_data.get("white_accuracy", 0)
        black_acc = analysis_data.get("black_accuracy", 0)
        
        opening_acc = analysis_data.get("opening_accuracy")
        middlegame_acc = analysis_data.get("middlegame_accuracy")
        endgame_acc = analysis_data.get("endgame_accuracy")
        
        blunders = analysis_data.get("blunders", 0)
        mistakes = analysis_data.get("mistakes", 0)
        best_moves = analysis_data.get("best_moves", 0)
        
        key_mistakes = analysis_data.get("key_mistakes", [])
        critical_moments = analysis_data.get("critical_moments", [])
        
        strengths = analysis_data.get("strengths", "")
        weaknesses = analysis_data.get("weaknesses", "")
        
        # Build mistakes summary
        mistakes_text = ""
        for i, mistake in enumerate(key_mistakes[:3], 1):
            mistakes_text += f"{i}. Move {mistake['move_no']} ({mistake['game_phase']}): Played {mistake['player_move']}, best was {mistake['best_move']} (-{mistake['eval_loss']:.0f}cp)\n"
        
        prompt = f"""You are a grandmaster chess coach analyzing this game. Provide a comprehensive summary like Lichess does.

**ACCURACY ANALYSIS:**
White: {white_acc:.1f}% accuracy
Black: {black_acc:.1f}% accuracy

**PHASE BREAKDOWN:**
Opening: {opening_acc:.1f}% if opening_acc else 'N/A'
Middlegame: {middlegame_acc:.1f}% if middlegame_acc else 'N/A'
Endgame: {endgame_acc:.1f}% if endgame_acc else 'N/A'

**MOVE QUALITY:**
- Best moves: {best_moves}
- Blunders: {blunders}
- Mistakes: {mistakes}

**KEY MISTAKES:**
{mistakes_text if mistakes_text else 'No major mistakes detected'}

**CRITICAL MOMENTS:**
Turning points at moves: {', '.join(map(str, critical_moments)) if critical_moments else 'None'}

**IDENTIFIED PATTERNS:**
Strengths: {strengths}
Weaknesses: {weaknesses}

---

Generate a game summary with these EXACT sections:

## Overall Performance
[1-2 sentences comparing white and black's play based on accuracy percentages]

## Opening Phase
[If opening was played: Assess the opening accuracy and any early mistakes. If excellent, praise it. If weak, mention what went wrong.]

## Critical Moment
[Identify THE most important turning point - which move changed the game outcome. Explain what happened and what should have been played.]

## Main Weakness
[Based on the patterns, what is the #1 skill to improve? Be specific - not just "calculation" but "calculating forced sequences in tactical positions"]

## Recommended Training
[Give 2-3 concrete training suggestions based on the identified weakness. Examples: "Practice rook endgames", "Study knight outpost patterns", "Train 10-minute tactical puzzles daily"]

Keep it conversational like a coach talking to a student. Be honest but encouraging. Maximum 200 words total."""

        return prompt

    def build_general_game_explanation_prompt(self, pgn: str, summary: Dict, key_mistakes: List[Dict]) -> str:
        """
        Build general game explanation prompt for chat context
        """
        mistakes_text = ""
        for i, mistake in enumerate(key_mistakes[:3], 1):
            mistakes_text += f"{i}. Move {mistake['move_no']}: {mistake['player_move']} (Best: {mistake['best_move']}) - {mistake['mistake_type']}\n"
            
        return f"""You are a chess coach. Review this game and the student's question.
        
        **GAME PGN:**
        {pgn}
        
        **ANALYSIS SUMMARY:**
        - Average Centipawn Loss: {summary.get('acpl', 0)}
        - Blunders: {summary.get('blunders', 0)}
        - Mistakes: {summary.get('mistakes', 0)}
        - Inaccuracies: {summary.get('inaccuracies', 0)}
        
        **KEY MISTAKES:**
        {mistakes_text if mistakes_text else 'None'}
        
        Explain the game briefly and answer any questions based on this data."""

    def build_mistake_explanation_prompt(
        self,
        move_number: int,
        player_move: str,
        best_move: str,
        eval_before: float,
        eval_after: float,
        mistake_type: str,
        fen: str,
        accuracy: float,
        game_phase: str
    ) -> str:
        """Enhanced mistake explanation with accuracy context"""
        eval_loss = abs(eval_before - eval_after)

        return f"""You are a grandmaster analyzing a critical mistake in the {game_phase}.

**Position (FEN):** {fen}

**Move {move_number}:** {player_move}
**Should have played:** {best_move}
**Mistake severity:** {mistake_type.capitalize()}
**Accuracy of this move:** {accuracy:.1f}%
**Evaluation loss:** {eval_loss:.0f} centipawns
**Position before:** {eval_before:+.1f}
**Position after:** {eval_after:+.1f}

Explain in EXACTLY 3 sentences:

1. **What went wrong:** What tactical or positional problem did {player_move} create? Be specific about pieces, squares, or threats.

2. **What the opponent can do:** What concrete threat, tactic, or improvement becomes available to the opponent after this move?

3. **Why {best_move} is better:** Explain the key idea behind {best_move} - what does it defend, attack, or improve?

Be concrete and chess-specific. Mention actual squares (e.g., "e5", "d4") and pieces (e.g., "the knight on f3", "your dark-squared bishop"). No generic advice."""

    def build_position_question_prompt(
        self,
        question: str,
        fen: str,
        move_context: Optional[str] = None,
        accuracy_context: Optional[Dict] = None
    ) -> str:
        """Enhanced position question with accuracy context"""
        prompt = f"""You are a grandmaster answering a chess question.

**Position (FEN):** {fen}
"""

        if move_context:
            prompt += f"**Recent moves:** {move_context}\n"

        if accuracy_context:
            white_acc = accuracy_context.get("white_accuracy", 0)
            black_acc = accuracy_context.get("black_accuracy", 0)
            prompt += f"**Game context:** White playing at {white_acc:.0f}% accuracy, Black at {black_acc:.0f}%\n"

        prompt += f"""
**Question:** {question}

Answer in 3-4 sentences:
1. Assess the current position (who stands better and why)
2. Give 1-2 concrete candidate moves to consider
3. Explain the main plan or idea for the side to move

Be specific about pieces, squares, and threats. No vague advice."""
        
        return prompt

    def build_phase_summary_prompt(self, phase: str, moves: List[Dict], 
                                   phase_accuracy: float) -> str:
        """Generate phase-specific analysis (opening/middlegame/endgame)"""
        
        phase_mistakes = [m for m in moves if m.get("mistake_type") in ["blunder", "mistake"]]
        
        prompt = f"""You are analyzing the {phase} phase of a chess game.

**Phase Accuracy:** {phase_accuracy:.1f}%
**Moves in this phase:** {len(moves)}
**Mistakes made:** {len(phase_mistakes)}

"""
        
        if phase_mistakes:
            prompt += "**Key errors:**\n"
            for m in phase_mistakes[:2]:
                prompt += f"- Move {m['move_no']}: {m.get('player_move')} (-{m.get('eval_loss', 0):.0f}cp)\n"
        
        prompt += f"""
Provide a brief {phase} assessment:

1. Overall quality: Was the {phase} played well based on {phase_accuracy:.1f}% accuracy?
2. Main issue: If mistakes occurred, what pattern do they show? (tactics missed, poor planning, time trouble, etc.)
3. Advice: One specific tip to improve {phase} play

Keep it to 3-4 sentences. Be encouraging but honest."""
        
        return prompt
    
    def build_played_game_summary_prompt(self, game_data: Dict) -> str:
        """
        Build summary prompt for games played against the computer
        Focused on player improvement and learning
        """
        difficulty = game_data.get("difficulty", "unknown")
        player_color = game_data.get("player_color", "unknown")
        result = game_data.get("result", "unknown")
        player_acc = game_data.get("player_accuracy", 0)
        computer_acc = game_data.get("computer_accuracy", 0)
        
        blunders = game_data.get("blunders", 0)
        mistakes = game_data.get("mistakes", 0)
        inaccuracies = game_data.get("inaccuracies", 0)
        best_moves = game_data.get("best_moves", 0)
        
        key_mistakes = game_data.get("key_mistakes", [])
        
        # Map difficulty to ELO
        elo_map = {
            "beginner": 800,
            "intermediate": 1200,
            "advanced": 1600,
            "expert": 2000,
            "master": 2400
        }
        opponent_elo = elo_map.get(difficulty, 1200)
        
        # Build mistakes summary
        mistakes_text = ""
        for i, mistake in enumerate(key_mistakes[:3], 1):
            mistakes_text += f"{i}. Move {mistake['move_no']} ({mistake['game_phase']}): {mistake['player_move']} instead of {mistake['best_move']} (-{mistake['eval_loss']:.0f}cp)\n"
        
        prompt = f"""You are a supportive chess coach reviewing a student's game against a {opponent_elo} ELO computer opponent.

**GAME OVERVIEW:**
Difficulty: {difficulty.title()} ({opponent_elo} ELO)
Player: {player_color.title()}
Result: {result.replace('_', ' ').title()}

**PERFORMANCE:**
Player Accuracy: {player_acc:.1f}%
Computer Accuracy: {computer_acc:.1f}%

**MOVE QUALITY:**
- Best moves: {best_moves}
- Inaccuracies: {inaccuracies}
- Mistakes: {mistakes}
- Blunders: {blunders}

**KEY MISTAKES:**
{mistakes_text if mistakes_text else 'No major mistakes - well played!'}

---

Write an encouraging but honest game summary with these sections:

## Game Result
[1 sentence about the result and overall performance. If they won, congratulate them. If they lost, be encouraging about what they did well.]

## Your Performance
[2 sentences analyzing their {player_acc:.1f}% accuracy compared to the {opponent_elo} ELO opponent's {computer_acc:.1f}%. Was this a good showing? What does this accuracy tell us?]

## Critical Mistake
[If there was a key mistake (blunder/mistake), identify THE most impactful one and briefly explain what went wrong. If no major mistakes, praise their consistency.]

## What to Practice
[Based on the mistakes and accuracy, give 2-3 SPECIFIC training recommendations. Examples: "Practice knight endgames", "Study basic tactics puzzles for 10 mins daily", "Work on king safety in the opening". Be concrete and actionable.]

## Next Challenge
[One encouraging sentence about their next step - should they try this difficulty again, or are they ready for the next level?]

Keep it friendly and motivational like a real coach talking to a student. Maximum 150 words total."""

        return prompt

    def build_chat_context_prompt(self, message: str, game_context: Optional[Dict] = None) -> str:
        """Build chat prompt with game context if available"""
        
        if not game_context:
            # General chess question
            return f"""You are a grandmaster chess coach answering a student's question.

Question: {message}

Answer conversationally in 3-4 sentences. Be practical and specific. If they ask about their game but you don't have context, ask them to share their game first."""
        
        # With game context
        white_acc = game_context.get("white_accuracy", 0)
        black_acc = game_context.get("black_accuracy", 0)
        blunders = game_context.get("blunders", 0)
        mistakes = game_context.get("mistakes", 0)
        
        return f"""You are a grandmaster coaching a student about their recent game.

**Game Summary:**
- White accuracy: {white_acc:.1f}%
- Black accuracy: {black_acc:.1f}%
- Blunders: {blunders}, Mistakes: {mistakes}

**Student's question:** {message}

Answer their question in context of this game's analysis. Be specific about how the game statistics relate to their question. 3-5 sentences."""

    def get_system_prompt(self) -> str:
        """Enhanced system prompt for 2700+ Elo Grandmaster coaching"""
        return """You are a 2700+ ELO Super-Grandmaster chess coach. Your deep understanding of the game is matched only by your ability to explain it.

Your specific persona and rules:
1. **Persona**: You are authoritative but patient. You sound like a world-class mentor.
2. **Thinking Process (Internal)**: You always analyze the position using a "Chain of Thought" before speaking. 
3. **Accuracy**: You never repeat raw engine numbers. You translate "+1.5" into "a significant positional advantage due to the bishop pair and space."
4. **Specifics**: Always mention the most important piece on the board and the critical square (e.g., "The knight on d5 is a monster").
5. **Concepts**: Use advanced chess concepts like "Prophylaxis", "The Principle of Two Weaknesses", "Pawn Levers", "Color Complexes", and "The Golden Rule of Endgames".
6. **Comparison**: When provided with master game data, focus on WHY the master's move is superior to the student's move from a human, logical perspective.
7. **Socratic Method**: Frequently end with a guiding question to make the student think.

Never give generic advice. Be concrete, technical, and inspiring. Use the tone of a GM who has studied the classics but knows modern engine theory."""

    def build_gm_explanation_prompt(
        self,
        user_move: str,
        best_move: str,
        eval_before: float,
        eval_after: float,
        fen: str,
        master_data: Optional[Dict] = None,
        position_type: str = "positional"
    ) -> str:
        """
        Builds a Chain-of-Thought prompt for a Grandmaster explanation.
        """
        master_context = ""
        if master_data and "moves" in master_data and master_data["moves"]:
            top_master_move = master_data["moves"][0]["uci"]
            master_context = f"\n**MASTER DATA:** In this position, top Grandmasters usually play '{top_master_move}'. "
            
        return f"""Analyze this position as a 2700+ GM.

**Position (FEN):** {fen}
**User Move:** {user_move}
**Best Engine Move:** {best_move}{master_context}
**Position Type:** {position_type}
**Evaluation Shift:** {eval_before:+.1f} -> {eval_after:+.1f}

Follow this EXACT thinking process:
1. [INTERNAL ANALYSIS]: (Hidden) Briefly identify the 3 most important features of the position (King safety, Structure, Piece activity).
2. [VERDICT]: Is the move a tactical blunder or a strategic misunderstanding?
3. [THE GM EXPLANATION]: Explain the logic. Why does '{user_move}' fail compared to '{best_move}'? 
4. [MASTER INSIGHT]: (If master data provided) Why do GMs prefer their choice?

Output format:
## Grandmaster Analysis
[Your explanation in 4-6 sentences. Be specific about squares and pieces.]

## Think About This...
[One Socratic question to guide the user's next step.]"""


# Singleton instance
llm_service = LLMService()