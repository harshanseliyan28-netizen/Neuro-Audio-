import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { ClerkProvider, useAuth } from "@clerk/clerk-react";
import App from "./App.tsx";
import "./index.css";

const publishableKey = (import.meta.env.VITE_CLERK_PUBLISHABLE_KEY || "").trim();

function ClerkWiredApp() {
  const { isSignedIn, getToken } = useAuth();
  return (
    <App
      clerkEnabled={true}
      isSignedIn={Boolean(isSignedIn)}
      getToken={() => getToken()}
    />
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    {publishableKey ? (
      <ClerkProvider publishableKey={publishableKey}>
        <ClerkWiredApp />
      </ClerkProvider>
    ) : (
      <App clerkEnabled={false} />
    )}
  </StrictMode>,
);
