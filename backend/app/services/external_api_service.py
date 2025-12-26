import aiohttp
import logging
import chess
from typing import Optional, Dict, List
import json

logger = logging.getLogger(__name__)

class ExternalAPIService:
    def __init__(self):
        self.lichess_base_url = "https://lichess.org/api"
        self.chess_com_base_url = "https://api.chess.com/pub"

    async def get_cloud_eval(self, fen: str, multi_pv: int = 1) -> Optional[Dict]:
        """
        Fetch cloud evaluation from Lichess for a given FEN.
        Returns evaluation data including depth, score, and pv.
        """
        # Encode FEN for URL
        import urllib.parse
        encoded_fen = urllib.parse.quote(fen)
        url = f"{self.lichess_base_url}/cloud-eval?fen={encoded_fen}&multiPv={multi_pv}"
        
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url, timeout=aiohttp.ClientTimeout(total=5)) as response:
                    if response.status == 200:
                        data = await response.json()
                        logger.info(f"Retrieved cloud eval for FEN: {fen[:20]}...")
                        return data
                    elif response.status == 404:
                        logger.debug(f"No cloud eval found for FEN: {fen[:20]}...")
                        return None
                    else:
                        logger.warning(f"Lichess Cloud Eval error {response.status}")
                        return None
        except Exception as e:
            logger.error(f"Error fetching Lichess Cloud Eval: {e}")
            return None

    async def get_opening_stats(self, fen: str, play_type: str = "master") -> Optional[Dict]:
        """
        Fetch opening statistics from Lichess Opening Explorer.
        play_type can be 'master' or 'lichess'.
        """
        import urllib.parse
        encoded_fen = urllib.parse.quote(fen)
        # play_type: 'master' or 'lichess'
        endpoint = "masters" if play_type == "master" else "lichess"
        url = f"https://explorer.lichess.ovh/{endpoint}?fen={encoded_fen}"
        
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url, timeout=aiohttp.ClientTimeout(total=5)) as response:
                    if response.status == 200:
                        data = await response.json()
                        return data
                    else:
                        logger.warning(f"Lichess Explorer error {response.status}")
                        return None
        except Exception as e:
            logger.error(f"Error fetching opening stats: {e}")
            return None

    async def get_chess_com_archives(self, username: str) -> List[str]:
        """
        Get list of monthly game archives for a Chess.com user.
        """
        url = f"{self.chess_com_base_url}/player/{username}/games/archives"
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url, timeout=aiohttp.ClientTimeout(total=5)) as response:
                    if response.status == 200:
                        data = await response.json()
                        return data.get("archives", [])
                    else:
                        logger.warning(f"Chess.com API error {response.status}")
                        return []
        except Exception as e:
            logger.error(f"Error fetching Chess.com archives: {e}")
            return []

    async def get_chess_com_games(self, archive_url: str) -> List[Dict]:
        """
        Fetch games from a specific Chess.com monthly archive.
        """
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(archive_url, timeout=aiohttp.ClientTimeout(total=10)) as response:
                    if response.status == 200:
                        data = await response.json()
                        return data.get("games", [])
                    else:
                        logger.warning(f"Chess.com archive error {response.status}")
                        return []
        except Exception as e:
            logger.error(f"Error fetching Chess.com games: {e}")
            return []

# Singleton instance
external_api_service = ExternalAPIService()
