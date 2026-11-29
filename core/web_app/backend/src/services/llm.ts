import { GoogleGenAI } from "@google/genai";
import type { Config } from "../config.js";

export class GeminiClient {
  private readonly client: GoogleGenAI;

  constructor(private readonly config: Config["gemini"]) {
    this.client = new GoogleGenAI({ apiKey: config.apiKey });
  }

  get modelName(): string {
    return this.config.modelName;
  }

  async generate(prompt: string): Promise<string> {
    const response = await this.client.models.generateContent({
      model: this.config.modelName,
      contents: prompt,
    });
    return response.text ?? "";
  }
}
