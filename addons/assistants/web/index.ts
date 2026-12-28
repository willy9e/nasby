// The Assistants add-on in the browser (the owner's)
import { register } from "@core/addons";
import { actions, viewAssistants } from "./assistants";

register({
  id: "assistants",
  nav: [["assistants", "Assistants", "bot"]],
  pages: { assistants: viewAssistants },
  actions,
});
