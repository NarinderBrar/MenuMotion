import { filterResults } from "../../../packages/lab-runtime/src/explorer.ts";
import type {
  Preset,
  Results,
} from "../../../packages/lab-runtime/src/explorer.ts";
const scope = globalThis as unknown as {
  onmessage: (
    event: MessageEvent<{ id: number; results: Results; preset: Preset }>,
  ) => void;
  postMessage: (value: unknown) => void;
};
scope.onmessage = ({ data }) => {
  scope.postMessage({
    id: data.id,
    rows: filterResults(data.results, data.preset),
  });
};
