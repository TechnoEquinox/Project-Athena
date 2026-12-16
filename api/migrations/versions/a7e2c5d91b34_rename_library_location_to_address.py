# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Connor Bailey

"""Rename the library location setting to library address, and add {appointment_location}

Revision ID: a7e2c5d91b34
Revises: c8d4a1f6e302
Create Date: 2026-12-15 18:30:00.000000

"""
from alembic import op


# revision identifiers, used by Alembic.
revision = 'a7e2c5d91b34'
down_revision = 'c8d4a1f6e302'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('email_settings', schema=None) as batch_op:
        batch_op.alter_column('library_location', new_column_name='library_address')
    # Templates an admin already customized: "Where: {library_location}" now means the booking's location.
    op.execute(
        "UPDATE email_template SET "
        "subject = replace(subject, '{library_location}', '{appointment_location}'), "
        "body_html = replace(body_html, '{library_location}', '{appointment_location}')"
    )


def downgrade():
    op.execute(
        "UPDATE email_template SET "
        "subject = replace(subject, '{appointment_location}', '{library_location}'), "
        "body_html = replace(body_html, '{appointment_location}', '{library_location}')"
    )
    with op.batch_alter_table('email_settings', schema=None) as batch_op:
        batch_op.alter_column('library_address', new_column_name='library_location')