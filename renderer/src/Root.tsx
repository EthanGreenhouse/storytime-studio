import React from "react";
import { loadFonts } from "./fonts";
import { StorytimeCompositions } from "./storytime/Compositions";

loadFonts();

/** Studio mode: the renderer only draws storytime episodes (StoryShort + StoryThumb). */
export const Root: React.FC = () => <StorytimeCompositions />;
