import React from "react";
import { loadFonts } from "./fonts";
import { StorytimeCompositions } from "./storytime/Compositions";

loadFonts();

/** Studio mode (PLAN D56): the renderer only draws storytime episodes (StoryShort + StoryThumb). */
export const Root: React.FC = () => <StorytimeCompositions />;
