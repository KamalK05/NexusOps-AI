"""Authentication routes."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from api.schemas import AuthUser, LoginRequest, LoginResponse
from src.database.db import get_employee_for_auth
from src.security.auth import create_access_token, get_current_user, verify_password

router = APIRouter(prefix="/api/v1/auth", tags=["Auth"])


@router.post("/login", response_model=LoginResponse)
def login(payload: LoginRequest) -> LoginResponse:
    """Authenticates an employee by Employee ID and password and returns a JWT access token."""
    emp_id = payload.employee_id.strip().upper()
    employee = get_employee_for_auth(emp_id)
    if not employee or not verify_password(payload.password, employee.get("password_hash") or ""):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Employee ID or password.",
        )

    token = create_access_token(
        emp_id,
        extra={
            "department": employee.get("department"),
            "role": employee.get("role_title"),
            "is_admin": int(employee.get("is_admin") or 0),
        },
    )
    return LoginResponse(
        access_token=token,
        token_type="bearer",
        user=AuthUser(
            employee_id=employee["employee_id"],
            full_name=employee["full_name"],
            email=employee.get("email"),
            department=employee.get("department"),
            role_title=employee.get("role_title"),
            location=employee.get("location"),
            gender=employee.get("gender") or "other",
            is_support_agent=int(employee.get("is_support_agent") or 0),
            is_admin=int(employee.get("is_admin") or 0),
        ),
    )


@router.get("/me", response_model=AuthUser)
def auth_me(current_user: dict[str, Any] = Depends(get_current_user)) -> AuthUser:
    """Returns the currently authenticated employee profile from the JWT."""
    return AuthUser(
        employee_id=current_user["employee_id"],
        full_name=current_user["full_name"],
        email=current_user.get("email"),
        department=current_user.get("department"),
        role_title=current_user.get("role_title"),
        location=current_user.get("location"),
        gender=current_user.get("gender") or "other",
        is_support_agent=int(current_user.get("is_support_agent") or 0),
        is_admin=int(current_user.get("is_admin") or 0),
    )