import { pipeline, type FeatureExtractionPipeline } from "@huggingface/transformers";

/**
 * ONNX port of sentence-transformers' all-MiniLM-L6-v2, the model the ingestion
 * worker embeds chunks with. The question must be embedded by the same model,
 * or its vector won't be comparable to the stored ones.
 */
const EMBEDDING_MODEL_NAME = "Xenova/all-MiniLM-L6-v2";

let extractor: Promise<FeatureExtractionPipeline> | undefined;

function getExtractor(): Promise<FeatureExtractionPipeline> {
  // Load the model once (downloaded and cached on first use) and share it.
  // On failure, clear the cache so the next request retries the load.
  extractor ??= pipeline("feature-extraction", EMBEDDING_MODEL_NAME, { dtype: "fp32" }).catch(
    (err: unknown) => {
      extractor = undefined;
      throw err;
    },
  );
  return extractor;
}

/** Load the embedding model ahead of the first request. */
export async function warmUpEmbedder(): Promise<void> {
  await getExtractor();
}

/** Embed text the way sentence-transformers does for this model: mean pooling, then L2 normalization. */
export async function embed(text: string): Promise<number[]> {
  const model = await getExtractor();
  const output = await model(text, { pooling: "mean", normalize: true });
  return Array.from(output.data as Float32Array);
}
