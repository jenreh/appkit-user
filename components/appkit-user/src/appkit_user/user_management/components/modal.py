"""The frame of the dialogs to add and edit something."""

import reflex as rx

import appkit_mantine as mn

__all__ = ["form_modal"]


def form_modal(
    title: str,
    opened: bool | rx.Var,
    on_close: rx.EventHandler,
    on_submit: rx.EventHandler,
    submit_label: str,
    content: rx.Component,
    loading: bool | rx.Var = False,
    size: str | rx.Var = "lg",
) -> rx.Component:
    """A dialog with a form, a cancel button and a button that submits it."""
    return mn.modal.root(
        mn.modal.overlay(background_opacity=0.5, blur=4),
        mn.modal.content(
            rx.form.root(
                mn.modal.header(
                    mn.modal.title(title),
                    mn.modal.close_button(),
                ),
                mn.modal.body(
                    content,
                ),
                _footer(submit_label, on_close, loading),
                on_submit=on_submit,
                reset_on_submit=False,
            ),
        ),
        opened=opened,
        on_close=on_close,
        size=size,
        centered=True,
    )


def _footer(
    submit_label: str, on_cancel: rx.EventHandler, loading: bool | rx.Var
) -> rx.Component:
    return mn.flex(
        mn.button(
            "Abbrechen",
            variant="subtle",
            on_click=on_cancel,
        ),
        mn.button(
            submit_label,
            type="submit",
            loading=loading,
        ),
        direction="row",
        gap="9px",
        justify="flex-end",
        p="16px",
        border_top="1px solid var(--mantine-color-default-border)",
        bg="var(--mantine-color-body)",
        w="100%",
        pos="sticky",
        style={"bottom": "0", "zIndex": "200"},
    )
