export type SemanticIndexJob = {
  id: string;
  asset_id: string;
  camera_id?: string | null;
  status: string;
  sample_interval_sec: number;
  execution_provider: string;
  effective_provider?: string | null;
  detector_provider?: string | null;
  index_mode?: string;
  error_he?: string | null;
  total_frames_est: number;
  processed_frames: number;
  stored_embeddings: number;
  detected_objects?: number;
  stored_objects?: number;
  object_counts?: Record<string, number>;
  progress_pct: number;
  elapsed_sec: number;
  embeddings_per_sec: number;
  model_id: string;
  model_revision: string;
  index_config_version: string;
  object_index_version?: string;
};

export type SemanticIndexAsset = {
  id: string;
  name_he: string;
  original_filename: string;
  duration_sec: number;
  width: number;
  height: number;
  fps: number;
  camera_id: string;
  index_status: string;
  indexed_frames: number;
  indexed_objects?: number;
  has_scene_index?: boolean;
  has_object_index?: boolean;
  needs_object_upgrade?: boolean;
  index_mode?: string | null;
  object_counts?: Record<string, number> | null;
  indexed_at?: string | null;
  model_id?: string | null;
  sample_interval_sec?: number | null;
  job?: SemanticIndexJob | null;
};

export type SemanticStatus = {
  feature_enabled: boolean;
  model: Record<string, unknown>;
  index_config_version: string;
  object_index_version?: string;
  allowed_sample_intervals_sec: number[];
  allowed_result_limits: number[];
  allowed_index_modes?: string[];
  allowed_search_modes?: string[];
  supported_object_classes?: string[];
  vector_storage_bytes: number;
  indexed_frame_count: number;
  indexed_object_count?: number;
  indexed_video_count: number;
  asset_count: number;
  semantic_data_dir: string;
};

export type SemanticSearchHit = {
  rank: number;
  asset_id: string;
  camera_id?: string | null;
  video_name: string;
  frame_index: number;
  timestamp_ms: number;
  timestamp_sec: number;
  width: number;
  height: number;
  thumbnail_url: string;
  crop_thumbnail_url?: string | null;
  score?: number | null;
  point_id: string;
  result_kind?: "scene" | "object" | string;
  class_name?: string | null;
  confidence?: number | null;
  bbox_xyxy?: number[] | null;
  color_decision?: Record<string, unknown> | null;
  decision?: string;
  rejection_reason?: string | null;
};

export type SemanticParsedQuery = {
  original: string;
  preferred_mode: string;
  object_classes: string[];
  color?: string | null;
  object_query_confident: boolean;
  notes_he?: string | null;
};

export type SemanticSearchResponse = {
  query: string;
  limit: number;
  search_mode?: string;
  parsed_query?: SemanticParsedQuery;
  latency_ms?: number | null;
  provider?: Record<string, unknown>;
  empty_message_he?: string | null;
  rejected_count?: number;
  results: SemanticSearchHit[];
  weak_results?: SemanticSearchHit[];
};
