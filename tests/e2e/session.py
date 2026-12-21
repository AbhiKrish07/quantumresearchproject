"""Create an isolated test identity in a browser context for workspace tests."""
import uuid

def onboard_test_user(page, base):
    request = page.context.request
    email = f"e2e-{uuid.uuid4().hex}@example.com"
    response = request.post(base + "/api/auth/signup", data={"email": email, "name": "Browser test", "password": "test-password-123"})
    assert response.ok, response.text()
    response = request.patch(base + "/api/me", data={"settings": {"onboarding_complete": 1}})
    assert response.ok, response.text()
