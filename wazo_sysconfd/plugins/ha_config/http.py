# Copyright 2022-2026 The Wazo Authors  (see the AUTHORS file)
# SPDX-License-Identifier: GPL-3.0-or-later

import ipaddress

from fastapi import APIRouter, Depends
from pydantic import BaseModel, validator

from wazo_sysconfd.plugins.ha_config.dependencies import get_ha_config_manager
from wazo_sysconfd.plugins.ha_config.ha import HAConfigManager, NodeType

router = APIRouter()


class HAConfig(BaseModel):
    node_type: NodeType
    remote_address: str

    class Config:
        use_enum_values = True

    @validator('remote_address')
    def _ipv4_address_unless_disabled(cls, remote_address, values):
        if not remote_address and values.get('node_type') == NodeType.DISABLED:
            return remote_address
        ipaddress.IPv4Address(remote_address)
        return remote_address


@router.get('/get_ha_config', status_code=200)
def get_ha_config(ha_config_manager: HAConfigManager = Depends(get_ha_config_manager)):
    return ha_config_manager.get_ha_config(None, None)


@router.post('/update_ha_config', status_code=200)
def post_update_ha_config(
    body: HAConfig,
    ha_config_manager: HAConfigManager = Depends(get_ha_config_manager),
):
    ha_config_manager.update_ha_config(body.dict(), None)
