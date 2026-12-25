import React from "react";
import { Composition, type CalculateMetadataFunction } from "remotion";
import { StoryShort, StoryThumb } from "./StoryShort";
import { defaultSpec, type StorySpec } from "./types";

const shortMeta: CalculateMetadataFunction<StorySpec> = ({ props }) => ({
  durationInFrames: Math.max(1, Math.round(props.duration_s * props.fps)),
  fps: props.fps,
  width: 1080,
  height: 1920,
});
const thumbMeta: CalculateMetadataFunction<StorySpec> = ({ props }) => ({ durationInFrames: 1, fps: props.fps, width: 1080, height: 1920 });

/** The storytime channel's compositions (PLAN D25); registered from Root.tsx. */
export const StorytimeCompositions: React.FC = () => (
  <>
    <Composition id="StoryShort" component={StoryShort} width={1080} height={1920} fps={30} durationInFrames={180} defaultProps={defaultSpec} calculateMetadata={shortMeta} />
    <Composition id="StoryThumb" component={StoryThumb} width={1080} height={1920} fps={30} durationInFrames={1} defaultProps={defaultSpec} calculateMetadata={thumbMeta} />
  </>
);
