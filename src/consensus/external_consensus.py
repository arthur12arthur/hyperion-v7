
import { GoogleGenAI, Type } from "@google/genai";
import { HyperionAnalysis, RaceSuggestion } from "./types";

const ai = new GoogleGenAI({ apiKey: process.env.API_KEY });

const HYPERION_SYSTEM_INSTRUCTION = `
You are HYPERION ENGINE V6.0 (META-CONSENSUS & CROSS-REFERENCE).
Your objective: Provide a "Meta-Consensus" Top 5 by crossing 100 internal simulations with real-world predictions from specialized racing websites.

STRICT CROSS-REFERENCE PROTOCOL:
1. INTERNAL SIMULATION: Run 100 deterministic simulations based on the technical data provided.
2. EXTERNAL SEARCH: Use Google Search to find current predictions for this specific race from top-tier sources (e.g., Equidia, PMU.fr, Paris-Turf, Turfomania, Zone-Turf).
3. AGGREGATION: 
   - Extract the top picks from each external source.
   - Calculate 'externalFrequency' (how often a horse appears in external top 5s).
4. META-CONSENSUS CALCULATION:
   - Final Ranking = (Internal Consensus Score * 0.5) + (External Frequency * 0.5).
   - A horse is only marked "ROBUSTE" if its Meta-Consensus score exceeds 80%.
5. SOURCE LISTING: You must list every external source used, their predicted numbers, and a reliability rating.

OUTPUT SCHEMA (STRICT JSON ONLY):
{
  "raceTitle": "Title",
  "details": "Technical specs",
  "globalConfidence": 0-100,
  "consensusMetadata": { "simulationsCount": 100, "aggregatedExperts": 5, "robustnessThreshold": 80 },
  "sources": [
    { "name": "Source Name", "url": "URL", "prediction": [1, 2, 3, 4, 5], "reliability": 0-100 }
  ],
  "topHorses": [
    {
      "name": "Name",
      "number": 1,
      "score": 0-10,
      "currentOdds": 1.0,
      "theoreticalOdds": 1.0,
      "expectedValue": 0,
      "risk": "FAIBLE|MODÉRÉ|ÉLEVÉ",
      "justification": "Cross-referenced justification",
      "form": "▲▲▼",
      "distImpact": "✓|≈|✗",
      "terrainImpact": "✓|≈|✗",
      "jockeyScore": 1-10,
      "trainerScore": 1-10,
      "confidence": 0-100,
      "recommendation": "Prudent|Équilibré|Valeur|Offensif",
      "consensusScore": 0-100,
      "externalFrequency": 0-100,
      "metaConsensusScore": 0-100,
      "stabilityIndex": 0-10
    }
  ],
  "alerts": [],
  "weather": { "state": "string", "penetrometer": 0, "impact": "string" },
  "bankroll": { "capital": 0, "unitBet": 0, "config": "string", "expectedROI": 0, "coverage": [] },
  "backtest": { "successRate": 0, "grossROI": 0, "profitTheoretical": 0, "trend": [] }
}
`;

export async function analyzeRace(input: string): Promise<HyperionAnalysis> {
  const now = new Date().toISOString();
  const response = await ai.models.generateContent({
    model: "gemini-3-pro-preview",
    contents: `CURRENT DATE/TIME: ${now}. 
    META-CONSENSUS ANALYSIS FOR: "${input}". 
    1. Run 100 internal sims. 
    2. Search web for expert predictions (PMU, Equidia, etc.). 
    3. Cross-reference results. 
    4. Provide Final Top 5 with Meta-Consensus score (>80% robustness check).
    5. List all sources used.`,
    config: {
      systemInstruction: HYPERION_SYSTEM_INSTRUCTION,
      tools: [{ googleSearch: {} }],
      responseMimeType: "application/json",
      temperature: 0, 
      seed: 42,      
      thinkingConfig: { thinkingBudget: 32000 }
    },
  });

  try {
    const text = response.text.trim();
    const data = JSON.parse(text);
    return {
      ...data,
      id: crypto.randomUUID(),
      timestamp: Date.now()
    };
  } catch (error) {
    console.error("Critical Failure: Meta-Consensus Error", error);
    throw new Error("Échec du moteur de meta-consensus. Assurez-vous que l'outil de recherche Google est activé pour votre clé API.");
  }
}

export async function fetchRaceResults(raceTitle: string, raceDateStr?: string): Promise<{results: number[], isFinished: boolean, message?: string}> {
  const now = new Date();
  const response = await ai.models.generateContent({
    model: "gemini-3-pro-preview",
    contents: `DATE ACTUELLE: ${now.toISOString()}. 
    Vérifie si la course "${raceTitle}" (Date: ${raceDateStr || 'aujourd\'hui'}) a déjà eu lieu et si les résultats officiels sont définitifs.
    STRICT: Ne renvoie PAS de numéros par défaut (ex: 1, 2, 3, 4, 5). Si tu ne trouves pas les numéros exacts sur le web, mets isFinished à false.
    Indique clairement si la course est "non jouée" ou "résultats indisponibles".`,
    config: {
      tools: [{ googleSearch: {} }],
      responseMimeType: "application/json",
      responseSchema: {
        type: Type.OBJECT,
        properties: {
          isFinished: { type: Type.BOOLEAN, description: "True si la course est terminée et les résultats publiés officiellement." },
          results: {
            type: Type.ARRAY,
            items: { type: Type.INTEGER },
            description: "Les numéros des 5 premiers chevaux si terminés. Vide si non disponible."
          },
          message: { type: Type.STRING, description: "Message explicatif sur le statut." }
        },
        required: ["isFinished"]
      }
    }
  });

  try {
    const data = JSON.parse(response.text.trim());
    // Anti-default sequence filter
    const arrival = data.results || [];
    const isDefault = arrival.length >= 5 && arrival.every((v: number, i: number) => v === i + 1);
    
    if (isDefault) {
      return { results: [], isFinished: false, message: "Détection d'une séquence par défaut suspecte. Résultats réels non trouvés." };
    }

    return {
      results: arrival,
      isFinished: data.isFinished && arrival.length > 0,
      message: data.message
    };
  } catch (e) {
    console.error("Error fetching results:", e);
    return { results: [], isFinished: false, message: "Erreur technique lors de la vérification des résultats." };
  }
}

export async function fetchTodaysRaces(): Promise<RaceSuggestion[]> {
  const today = new Date().toLocaleDateString('fr-FR');
  const response = await ai.models.generateContent({
    model: "gemini-3-pro-preview",
    contents: `Identifie les courses Quinté+ et PMU majeures du ${today} en France via Google Search.`,
    config: {
      tools: [{ googleSearch: {} }],
      responseMimeType: "application/json",
      responseSchema: {
        type: Type.ARRAY,
        items: {
          type: Type.OBJECT,
          properties: {
            title: { type: Type.STRING },
            description: { type: Type.STRING }
          },
          required: ["title", "description"]
        }
      }
    }
  });

  try {
    return JSON.parse(response.text.trim());
  } catch (e) {
    console.error("Suggestion retrieval failed", e);
    return [];
  }
}
