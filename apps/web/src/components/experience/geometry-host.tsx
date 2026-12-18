"use client";

import { createContext, useContext } from "react";

/** The focused video canvas, when it is the geometry editing surface. */
export const GeometryHostContext = createContext<HTMLElement | null>(null);

export function useGeometryHost(): HTMLElement | null {
  return useContext(GeometryHostContext);
}
