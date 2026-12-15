import logging
import os
from typing import Any, Dict, List, Union

from airflow.providers.fab.auth_manager.fab_auth_manager import FabAuthManager
from airflow.providers.fab.auth_manager.models import User
from airflow.providers.fab.auth_manager.security_manager.override import (
    FabAirflowSecurityManagerOverride,
)
from flask_appbuilder.const import AUTH_OAUTH
from typing_extensions import override

log = logging.getLogger(__name__)
log.setLevel(os.getenv("AIRFLOW__LOGGING__FAB_LOGGING_LEVEL", "INFO"))

## Define the security manager class to be used

FAB_ADMIN_ROLE = "Admin"
FAB_VIEWER_ROLE = "Viewer"
FAB_PUBLIC_ROLE = "Public"  # The "Public" role is given no permissions
# This is the cas-developers team id
TEAM_ID_A_FROM_GITHUB = 3204518
AUTH_TYPE = AUTH_OAUTH
AUTH_ROLES_SYNC_AT_LOGIN = True  # Checks roles on every login
AUTH_USER_REGISTRATION = (
    True  # allow users who are not already in the FAB DB to register
)
AUTH_USER_REGISTRATION_ROLE = "Public"
AUTH_ROLES_MAPPING = {
  "Viewer": ["Viewer"],
  "Admin": ["Admin"],
}

def team_parser(team_payload: Dict[str, Any]) -> List[int]:
    # Parse the team payload from Github however you want here.
    return [team["id"] for team in team_payload]


def map_roles(team_list: List[int]) -> List[str]:
    # Associate the team IDs with Roles here.
    # The expected output is a list of roles that FAB will use to Authorize the user.

    team_role_map = {
        TEAM_ID_A_FROM_GITHUB: FAB_ADMIN_ROLE,
    }
    return list(set(team_role_map.get(team, FAB_PUBLIC_ROLE) for team in team_list))

class GithubTeamAuthorizer(FabAirflowSecurityManagerOverride):
    # If you ever want to support other providers, see how it is done here:
    # https://github.com/dpgaspar/Flask-AppBuilder/blob/master/flask_appbuilder/security/manager.py#L550
    # https://airflow.apache.org/docs/apache-airflow-providers-fab/stable/auth-manager/sso.html
    def get_oauth_user_info(
        self, provider: str, resp: Any
    ) -> Dict[str, Union[str, List[str]]]:

        # Creates the user info payload from Github.
        # The user previously allowed your app to act on thier behalf,
        #   so now we can query the user and teams endpoints for their data.
        # Username and team membership are added to the payload and returned to FAB.

        remote_app = self.oauth_remotes[provider]
        me = remote_app.get("user")
        user_data = me.json()
        team_data = remote_app.get("user/teams")
        teams = team_parser(team_data.json())
        roles = map_roles(teams)
        log.debug(
            f"User info from Github: {user_data}\n" f"Team info from Github: {teams}"
        )
        return {"username": "github_" + user_data.get("login"), "role_keys": roles}



SECURITY_MANAGER_CLASS = GithubTeamAuthorizer

# If you wish, you can add multiple OAuth providers.
OAUTH_PROVIDERS = [
    {
        "name": "github",
        "icon": "fa-github",
        "token_key": "access_token",
        "remote_app": {
            "client_id": os.getenv("GH_CLIENT_ID"),
            "client_secret": os.getenv("GH_CLIENT_SECRET"),
            "api_base_url": "https://api.github.com",
            "client_kwargs": {"scope": "read:org, read:user"},
            "access_token_url": "https://github.com/login/oauth/access_token",
            "authorize_url": "https://github.com/login/oauth/authorize",
            "request_token_url": None,
        },
    },
]

# from Values.airflow.createUserJob.defaultUser.username
ALLOWED_API_USERS = {"cas-airflow-admin"}


class CasGitAuthManager(FabAuthManager):
    @override
    def create_token(self, headers: dict[str, str], body: dict[str, Any]) -> User | None:
        """
        Return the authenticated user for a given payload.

        If user is authenticated with GitHub, use the built-in token response.
        If not, check against known API users and authenticate with the DB.
        """
        # Built-in response with Oauth
        user = super().create_token(headers=headers, body=body)
        if user:
            return user

        # Response if username/pass
        username = body.get("username")
        password = body.get("password")

        if username in ALLOWED_API_USERS and password:
            # Check DB user to authenticate
            rotate_session_id = False
            db_user = self.security_manager.find_user(username=username)
            if db_user and db_user.password:
                return self.security_manager.auth_user_db(
                    username, password, rotate_session_id
                )

        return None
