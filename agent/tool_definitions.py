"""
agent/tool_definitions.py: the menu of tools that the AI model can see.

This is only a description. The code that runs is in tool_executor.py, and the
names must be the same in both files.

    description   the model reads this to decide WHEN to use the tool, so clear
                  wording here matters as much as code
    parameters    which arguments it must send (in JSON Schema format)

customer_id is left out on purpose. Our code adds it, so the model cannot ask
for another customer's data.
"""

TOOL_DEFINITIONS = [
    {
        "type": "function",
        "function": {
            "name": "get_order_details",
            "description": (
                "Retrieve complete details of a customer's order, "
                "including order status, items, payment information "
                "and shipment information. Use this when the customer "
                "asks about their order details or order status."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "order_number": {
                        "type": "string",
                        "description": (
                            "The customer's order number, digits only. "
                            "Example: 1001"
                        ),
                    }
                },
                "required": ["order_number"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_tracking_details",
            "description": (
                "Retrieve shipment information, delivery status, "
                "tracking number, carrier and tracking events. "
                "Use this when the customer asks where their package is."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "order_number": {
                        "type": "string",
                        "description": (
                            "The customer's order number, digits only. "
                            "Example: 1001"
                        ),
                    }
                },
                "required": ["order_number"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_cancellation_eligibility",
            "description": (
                "Check whether the customer's order is eligible "
                "for cancellation. This tool only checks eligibility. "
                "It does not cancel the order or create a request."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "order_number": {
                        "type": "string",
                        "description": (
                            "The customer's order number, digits only. "
                            "Example: 1001"
                        ),
                    }
                },
                "required": ["order_number"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_refund_eligibility",
            "description": (
                "Check whether the customer is eligible for a refund. "
                "Return the eligibility reason and refundable amount "
                "when available. This tool does not create a refund "
                "request or transfer money."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "order_number": {
                        "type": "string",
                        "description": (
                            "The customer's order number, digits only. "
                            "Example: 1001"
                        ),
                    }
                },
                "required": ["order_number"],
                "additionalProperties": False,
            },
        },
    },
    # These two save something. The code also checks that the customer said yes.
    {
        "type": "function",
        "function": {
            "name": "submit_cancellation_request",
            "description": (
                "Send a cancellation request for an order. Use this only "
                "after check_cancellation_eligibility said the order is "
                "eligible, you asked the customer if you should send the "
                "request, and they clearly said yes."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "order_number": {
                        "type": "string",
                        "description": (
                            "The customer's order number, digits only. "
                            "Example: 1001"
                        ),
                    },
                    "reason": {
                        "type": ["string", "null"],
                        "description": (
                            "Why the customer wants this, in a few words. "
                            "Only if they said it."
                        ),
                    },
                },
                "required": ["order_number"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "submit_refund_request",
            "description": (
                "Send a refund request for an order. Use this only after "
                "check_refund_eligibility said the order is eligible, you "
                "told the customer the amount and asked if you should send "
                "the request, and they clearly said yes."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "order_number": {
                        "type": "string",
                        "description": (
                            "The customer's order number, digits only. "
                            "Example: 1001"
                        ),
                    },
                    "reason": {
                        "type": ["string", "null"],
                        "description": (
                            "Why the customer wants this, in a few words. "
                            "Only if they said it."
                        ),
                    },
                },
                "required": ["order_number"],
                "additionalProperties": False,
            },
        },
    },
]
