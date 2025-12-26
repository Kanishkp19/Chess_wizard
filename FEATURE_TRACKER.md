# Chess Wizard - Feature Tracker & Roadmap

This document tracks the current implementation status of all requested features and outlines the priority for future development.

## 📊 Feature Status Tracker

| Feature | Priority | Phase | Status | Notes |
| :--- | :--- | :--- | :--- | :--- |
| **User Authentication** | 🔴 High | MVP | ⚠️ **Partial** | Backend has `user_id` support but no actual login flow yet (`default_user` is used). |
| **Play vs AI** | 🔴 High | MVP | ✅ **Done** | Fully functional with multiple difficulty levels and Stockfish integration. |
| **PGN Upload** | 🔴 High | MVP | ✅ **Done** | Users can paste and analyze raw PGN strings. |
| **Game Analysis** | 🔴 High | MVP | ✅ **Done** | Depth 20+ Stockfish analysis with move-by-move evaluation. |
| **Blunder Detection** | 🔴 High | MVP | ✅ **Done** | Automatic classification of Blunders, Mistakes, and Inaccuracies. |
| **Annotated Replay** | 🔴 High | MVP | ✅ **Done** | Interactive board synchronized with engine move evaluations. |
| **Evaluation Graph** | 🟠 Medium | MVP | ✅ **Done** | Visual line chart added to analysis screens using fl_chart. |
| **ELO Estimation** | 🟠 Medium | MVP | ❌ **Missing** | Accuracy data exists; formula for ELO estimation needs to be implemented. |
| **Game History** | 🟠 Medium | MVP | ✅ **Done** | Full game history screen with filtering and navigation to analysis. |
| **Stats Dashboard** | 🟠 Medium | MVP | ✅ **Done** | Shows win/loss/draw ratios and accuracy per difficulty level. |
| **AI Chat Tutor** | 🔵 Low | Adv | ✅ **Done** | Ollama integration for context-aware move explanations and game summaries. |
| **Natural Explanations** | 🔵 Low | Adv | ✅ **Done** | Seamlessly integrated into the chat system with chess-specific prompts. |
| **Weakness Detection** | 🔵 Low | Adv | ⚠️ **Partial** | Backend identifies patterns (tactics, opening theory), but not prominent in UI. |
| **Adaptive Difficulty** | 🔵 Low | Adv | ❌ **Missing** | Currently manual selection only. |
| **Personalized Puzzles**| 🔵 Low | Adv | ❌ **Missing** | Could be generated from user's "Critical Moments". |
| **Personalized Lessons** | 🔵 Low | Adv | ❌ **Missing** | Needs more data on user weaknesses. |
| **Opening Recs** | 🔵 Low | Adv | ❌ **Missing** | Needs opening book comparison. |
| **Offline Access** | 🔵 Low | Adv | ❌ **Missing** | Requires local engine and local DB sync. |
| **Subscription System** | 🔵 Low | Adv | ❌ **Missing** | Not currently a requirement. |
| **Deep Engine Analysis**| 🔵 Low | Adv | ✅ **Done** | Uses high-depth Stockfish (20+) in background workers. |
| **LCZero Integration** | 🔵 Low | Adv | ❌ **Missing** | Significant compute/GPU requirement. |

---

## 🚀 Priority Development Roadmap

Based on the current status, here is the ranked priority list for the next development cycles.

### 🛑 Priority 1: MVP COMPLETION (Immediate)
1. **User Authentication**: Implement a real authentication flow (Firebase or JWT) to enable personalization and multi-device sync.
2. ~~**Evaluation Graph**: Add a visual evaluation chart in the Game Analysis screen to show the game flow at a glance.~~ ✅ DONE
3. ~~**Full Game History List**: Create a dedicated screen to browse and re-open all past games stored in the database.~~ ✅ DONE

### 🚅 Priority 2: ENHANCED FEEDBACK (Next Cycle)
1. **Skill (ELO) Estimation**: Implement a rating estimation model based on ACPL and Accuracy performance.
2. **Visual Weakness Breakdown**: Expose the backend's "Strengths & Weaknesses" analysis in a dedicated UI card on the dashboard.
3. **Critical Moment Highlights**: Add a "jump to critical moment" feature in the analysis viewer.

### 🌟 Priority 3: ADVANCED COACHING (Future)
1. **Personalized Puzzles**: Generate puzzles from a user's own blunders to reinforce learning.
2. **Adaptive Difficulty**: Implement a system that suggests a difficulty level based on the user's recent win rate.
3. **Opening Coach**: Compare the user's opening moves with a master database and provide recommendations.

---

## 🛠️ Maintenance & Fixes
- **Engine Tuning**: Ensure Stockfish ELO mapping is consistently accurate across different host environments.
- **Chat Stability**: Continue monitoring Ollama connection latency and providing better retry states for mobile users.
- **Database Migrations**: Implement a more robust migration system (Alembic) as the schema continues to evolve.
